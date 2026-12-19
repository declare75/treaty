import asyncio
import json
from datetime import timedelta
from unittest.mock import patch
from django.db.backends.utils import CursorWrapper
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from catalog2.models import Announcement, Subject, Review

from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from treatyproj.asgi import application
from chat.models import CustomUser, Lesson, Message, Slot, Notice, Operation, Hold, Homework
from chat import billing


@override_settings(ALLOWED_HOSTS=["localhost", "testserver"], SECURE_SSL_REDIRECT=False,
                   CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
class ChatTests(TransactionTestCase):
    def setUp(self):
        self.users = [CustomUser.objects.create(email=f"{i}@example.org", balance=100, is_teacher=i == 0)
                      for i in range(3)]
        self.cookies = []
        for user in self.users:
            client = Client()
            client.force_login(user)
            self.cookies.append(client.cookies.output(header="").strip().encode())

    def ws(self, user, peer, after=0):
        headers = [(b"origin", b"http://localhost")]
        if user is not None:
            headers.append((b"cookie", self.cookies[user]))
        return WebsocketCommunicator(application, f"/ws/chat/{self.users[peer].pk}/?after={after}", headers=headers)

    async def test_three_connections(self):
        anon = self.ws(None, 0)
        self.assertEqual(await anon.connect(), (False, 4401))
        await anon.disconnect()
        a, b, c = self.ws(0, 1), self.ws(1, 0), self.ws(2, 0)
        for ws in (a, b, c):
            self.assertTrue((await ws.connect())[0])
            self.assertEqual((await ws.receive_json_from())["type"], "lessons")
        with patch.object(CursorWrapper, "execute", autospec=True, side_effect=CursorWrapper.execute) as sql:
            await asyncio.sleep(3)
            sql.assert_not_called()
        await a.send_json_to({"content": "Привет"})
        ack = await a.receive_json_from()
        self.assertEqual(ack["type"], "ack")
        self.assertEqual((await a.receive_json_from())["data"], ack["data"])
        self.assertEqual((await b.receive_json_from())["data"], ack["data"])
        await b.disconnect()
        await a.send_json_to({"content": "Пока нет связи"})
        await a.receive_json_from()
        await a.receive_json_from()
        b = self.ws(1, 0, ack["data"]["id"])
        self.assertTrue((await b.connect())[0])
        self.assertEqual((await b.receive_json_from())["data"]["content"], "Пока нет связи")
        await b.receive_json_from()
        await database_sync_to_async(Lesson.objects.create)(
            teacher=self.users[0], student=self.users[1], topic="Тема",
            duration=timedelta(hours=1), date_time=timezone.now())
        self.assertEqual((await b.receive_json_from())["type"], "lesson")
        self.assertTrue(await c.receive_nothing())
        for ws in (a, b, c):
            await ws.disconnect()

    def test_history_and_list(self):
        a, b, c = self.users
        self.client.force_login(a)
        Message.objects.bulk_create([Message(sender=a, receiver=b, content=str(i)) for i in range(101)])
        Message.objects.create(sender=c, receiver=a, content="Другой чат")
        page = self.client.get(reverse("chat_view", args=[b.pk]))
        self.assertEqual(len(page.context["initial_messages"]), 100)
        self.assertTrue(page.context["has_older"])
        self.assertEqual(page.context["initial_messages"][-1]["content"], "100")
        chats = self.client.get(reverse("chat_list_view")).context["chat_data"]
        self.assertEqual([x["last_message"].content for x in chats], ["Другой чат", "100"])

    def test_lesson_payment(self):
        a, b, _ = self.users
        self.client.force_login(a)
        response = self.client.post(reverse("schedule_lesson", args=[b.pk]), {
            "date_time": (timezone.localtime()+timedelta(days=5)).strftime("%Y-%m-%dT10:00"),
            "topic": "Тема", "price": "50", "duration": "01:00"})
        self.assertTrue(response.json()["success"])
        self.assertEqual(Lesson.objects.get().duration, timedelta(hours=1))
        self.client.force_login(b)
        url = reverse("confirm_lesson", args=[a.pk, Lesson.objects.get().pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(self.client.post(url).status_code, 404)
        b.refresh_from_db()
        self.assertEqual(b.balance, 50)
        a.refresh_from_db()
        self.assertEqual(a.balance,100)
        hold=Hold.objects.get()
        self.assertFalse(billing.settle(hold.pk))
        self.client.force_login(a)
        lesson=Lesson.objects.get()
        self.client.post(reverse("start_lesson",args=[b.pk,lesson.pk]))
        lesson.refresh_from_db()
        self.assertEqual(lesson.status,"scheduled")
        lesson.date_time=timezone.now()
        lesson.save()
        self.client.post(reverse("start_lesson",args=[b.pk,lesson.pk]))
        self.client.post(reverse("end_lesson",args=[b.pk,lesson.pk]))
        self.assertFalse(billing.settle(hold.pk))
        Hold.objects.update(release_at=timezone.now()-timedelta(minutes=1))
        self.assertTrue(billing.settle(hold.pk))
        self.assertFalse(billing.settle(hold.pk))
        a.refresh_from_db()
        self.assertEqual(a.balance,145)

    def test_missed_lesson_and_dispute(self):
        from django.core.management import call_command
        teacher,student,_=self.users
        self.client.force_login(student)
        for day in (1,2):
            slot=Slot.objects.create(teacher=teacher,start=timezone.now()+timedelta(days=day),topic="Физика",price=30)
            self.client.post(reverse("book_slot",args=[slot.pk]))
        missed,finished=Lesson.objects.order_by("pk")
        Lesson.objects.filter(pk=missed.pk).update(date_time=timezone.now()-timedelta(hours=2))
        finished.status="completed"
        finished.save()
        billing.completed(finished)
        self.client.post(reverse("dispute",args=[finished.hold.pk]),{"reason":"Нет звука"})
        Hold.objects.filter(lesson=finished).update(release_at=timezone.now()-timedelta(hours=1))
        with patch.dict("os.environ",{"VAPID_PRIVATE_KEY":""}):
            call_command("treaty_jobs")
        missed.refresh_from_db()
        self.assertEqual(missed.hold.status,"returned")
        student.refresh_from_db()
        self.assertEqual(student.balance,70)
        self.assertTrue(billing.settle(finished.hold.pk,"refund"))
        self.assertFalse(billing.settle(finished.hold.pk,"release"))
        student.refresh_from_db()
        self.assertEqual(student.balance,100)

    @patch.dict("os.environ",{"YOO_LIVE":"0","YOO_PAYOUT_ID":"123","YOO_PAYOUT_KEY":"test_fake"})
    def test_payout_canceled(self):
        import uuid
        teacher=self.users[0]
        self.client.force_login(teacher)
        Operation.objects.create(user=teacher,kind="earning",amount=80)
        key=str(uuid.uuid4())
        pending={"amount":{"currency":"RUB","value":"60.00"},"metadata":{"operation":key},
                 "status":"pending","test":True,"id":"po-123"}
        with patch("chat.billing.destination",return_value="test-method"), patch("chat.billing.requests.post") as post:
            post.return_value.json.return_value=pending
            for _ in range(2):
                self.client.post(reverse("transact",args=["withdraw"]),{"amount":"60","key":key})
            post.assert_called_once()
            self.assertEqual(post.call_args.kwargs["json"]["payment_method_id"],"test-method")
        teacher.refresh_from_db()
        self.assertEqual(teacher.balance,40)
        op=Operation.objects.get(key=key)
        for _ in range(2):
            billing.reconcile(op.pk,{**pending,"status":"canceled"})
        teacher.refresh_from_db()
        self.assertEqual(teacher.balance,100)
        self.assertEqual(billing.available(teacher),80)

    @patch.dict("os.environ",{"TREATY_LOCAL_AI":"1"})
    def test_local_draft_private(self):
        teacher,student,_=self.users
        url=reverse("draft")
        self.client.force_login(student)
        self.assertEqual(self.client.post(url,{"topic":"Геометрия"}).status_code,404)
        self.client.force_login(teacher)
        with patch("chat.study.requests.Session.post") as post:
            exercises = [{"question":f"Найдите площадь квадрата со стороной {i}.",
                          "solution":f"Возводим {i} в квадрат.","answer":str(i*i)} for i in (3,4,5)]
            content=json.dumps({"exercises":exercises})
            post.return_value.json.return_value={"choices":[{"message":{"content":content}}]}
            result=self.client.post(url,{"topic":"Геометрия","notes":"private"})
            self.assertEqual(result.status_code,200)
            self.assertEqual(self.client.post(url,{"topic":"Геометрия"}).status_code,200)
            self.assertIn("3. Найдите площадь квадрата со стороной 5.",result.json()["text"])
            self.assertNotIn("25",result.json()["text"])
            self.assertIn("3. Возводим 5 в квадрат.\nОтвет: 25",result.json()["teacher_solution"])
            self.assertEqual(post.call_args.args[0],"http://127.0.0.1:18088/v1/chat/completions")
            self.assertNotIn("private",str(post.call_args.kwargs["json"]))
            self.assertFalse(Homework.objects.exists())

    def test_incomplete_key_does_not_become_assignment(self):
        from chat.study import generate
        exercise={"question":"2 + 2?","solution":"Сложение","answer":"4"}
        with patch("chat.study.requests.Session.post") as post:
            for content in ("2 + 2? Ответ: 4",json.dumps({"exercises":[exercise,exercise,{**exercise,"answer":""}]})):
                post.return_value.json.return_value={"choices":[{"message":{"content":content}}]}
                response=generate("Сложение")
                self.assertEqual(response.status_code,502)
                self.assertNotIn("text",json.loads(response.content))

    @patch.dict("os.environ",{"TREATY_LOCAL_AI":"1"})
    def test_existing_solution_is_lesson_private(self):
        teacher,student,other=self.users
        other.is_teacher=True
        other.save(update_fields=["is_teacher"])
        lesson=Lesson.objects.create(teacher=teacher,student=student,topic="Арифметика",
            duration=timedelta(hours=1),date_time=timezone.now(),status="completed")
        task=Homework.objects.create(lesson=lesson,due=timezone.localdate(),assignment="5 + 2?",answer="Работа ученика")
        url=reverse("homework_solution",args=[task.pk])
        for user in (student,other):
            self.client.force_login(user)
            for action in ("save","generate"):
                self.assertEqual(self.client.post(url,{"action":action,"teacher_solution":"abc"}).status_code,404)
        self.client.force_login(teacher)
        with patch("chat.study.requests.Session.post") as post:
            post.return_value.json.return_value={"choices":[{"message":{"content":"Ответ: 7"}}]}
            result=self.client.post(url,{"action":"generate","assignment":"6 + 2?"})
            self.assertEqual(result.json()["teacher_solution"],"Ответ: 7")
            self.assertEqual(post.call_args.kwargs["json"]["messages"][-1]["content"],task.assignment)
        task.refresh_from_db()
        self.assertFalse(task.teacher_solution)
        self.client.post(url,{"action":"save","teacher_solution":"Ключ: 7"})
        task.refresh_from_db()
        self.assertEqual((task.teacher_solution,task.answer),("Ключ: 7","Работа ученика"))
        self.assertFalse(Notice.objects.filter(lesson=lesson).exists())
        self.client.force_login(student)
        self.assertNotContains(self.client.get(reverse("study")),"Ключ: 7")

    def test_external_confirmation(self):
        student=self.users[1]
        op=Operation.objects.create(user=student,kind="payment",amount=50,status="pending")
        result={"amount":{"currency":"RUB","value":"50.00"},"metadata":{"operation":str(op.key)},
                "status":"succeeded","paid":True,"test":True,"id":"payment-123"}
        with self.assertRaises(ValueError):
            billing.reconcile(op.pk,{**result,"amount":{"currency":"RUB","value":"60.00"}})
        billing.reconcile(op.pk,result)
        billing.reconcile(op.pk,result)
        student.refresh_from_db()
        self.assertEqual(student.balance,150)

    def test_subscription_and_trial(self):
        teacher,student,_=self.users
        self.client.force_login(student)
        start=timezone.now()+timedelta(days=1)
        for week in range(4):
            Slot.objects.create(teacher=teacher,start=start+timedelta(weeks=week),price=20,topic="Физика")
        first=Slot.objects.order_by("start").first()
        self.client.post(reverse("buy",args=[first.pk,4]))
        self.client.post(reverse("book_slot",args=[first.pk]),{"package":1,"weeks":"4"})
        self.assertEqual(student.packages.get().remaining,0)
        first.refresh_from_db()
        self.client.post(reverse("cancel_slot",args=[first.lesson_id]))
        self.assertEqual(student.packages.get().remaining,1)
        for day in (2,3):
            trial=Slot.objects.create(teacher=teacher,start=start+timedelta(days=day),trial=True,price=20,topic="Физика")
            self.client.post(reverse("book_slot",args=[trial.pk]))
        self.assertEqual(Lesson.objects.filter(price=0).count(),1)
        student.refresh_from_db()
        self.assertEqual(student.balance,20)

    def test_private_work_and_grading(self):
        a,b,c=self.users
        lesson=Lesson.objects.create(teacher=a,student=b,date_time=timezone.now(),
                                    duration=timedelta(hours=1),topic="Python",status="completed")
        self.client.force_login(a)
        self.client.post(reverse('student_notes',args=[b.pk]),{"notes":"Повторить линейные функции"})
        self.assertContains(self.client.get(reverse("study")),"Повторить линейные функции")
        key="Секретное решение: x = 33"
        self.client.post(reverse("homework",args=[0]),{"lesson":lesson.pk,"due":timezone.localdate(),
                         "assignment":"Задание 1","teacher_solution":key})
        task=Homework.objects.get()
        self.assertContains(self.client.get(reverse("study")),key)
        self.client.force_login(c)
        self.assertEqual(self.client.post(reverse("homework",args=[task.pk]),{"answer":"Ответ"}).status_code,404)
        self.client.force_login(b)
        student_page=self.client.get(reverse("study"))
        self.assertNotContains(student_page,"Повторить линейные функции")
        self.assertContains(student_page,"Задание 1")
        self.assertNotContains(student_page,key)
        self.client.post(reverse("homework",args=[task.pk]),{"answer":"Решение","teacher_solution":"Подмена"})
        self.client.force_login(a)
        self.client.post(reverse("homework",args=[task.pk]),{"score":"90"})
        task.refresh_from_db()
        self.assertEqual(task.score,90)
        self.assertEqual(task.teacher_solution,key)
        self.assertContains(self.client.get(reverse("study")),key)
        self.client.force_login(b)
        self.assertNotContains(self.client.get(reverse("study")),key)

    def test_push_due_only(self):
        from django.core.management import call_command
        from chat.models import BrowserPush
        from chat.calendar import inform
        teacher,student,_=self.users
        self.client.force_login(student)
        endpoint="https://fcm.googleapis.com/fcm/send/test"
        BrowserPush.objects.create(user=student,endpoint=endpoint,keys={})
        lesson=Lesson.objects.create(teacher=teacher,student=student,topic="Задачи",
            duration=timedelta(hours=1),date_time=timezone.now()+timedelta(days=2),status="scheduled")
        inform(lesson,"Запись")
        with patch.dict("os.environ",{"VAPID_PRIVATE_KEY":"local","VAPID_CONTACT":"mailto:local@example.test"}), \
                patch("pywebpush.webpush") as send:
            call_command("treaty_jobs")
            call_command("treaty_jobs")
            send.assert_called_once()
            self.assertEqual(send.call_args.kwargs["subscription_info"]["endpoint"],endpoint)
        self.assertFalse(Notice.objects.filter(reminder=True,pushed=True).exists())
        self.client.post("/subscribe/",{"endpoint":endpoint,"remove":True},content_type="application/json")
        self.assertFalse(student.subscriptions.exists())

    def test_calendar_booking_change_and_refund(self):
        teacher, student, other = self.users
        self.client.force_login(teacher)
        day = timezone.localdate() + timedelta(days=3)
        for at in ("12:00", "12:30", "13:00"):
            self.client.post(reverse("publish_slot"), {"start": f"{day}T{at}", "topic": "История", "price": "40"})
        first, second = Slot.objects.order_by("start")
        self.client.force_login(student)
        self.assertContains(self.client.get(reverse("availability", args=[teacher.pk]), {"date":day}), "История")
        self.client.post(reverse("book_slot",args=[first.pk]))
        lesson = Lesson.objects.get()
        self.assertEqual(Notice.objects.filter(reminder=True).count(), 4)
        self.assertContains(self.client.get(reverse("notices")), "Занятие забронировано")
        self.client.force_login(other)
        self.client.post(reverse("book_slot",args=[first.pk]))
        self.assertEqual(Lesson.objects.count(),1)
        self.assertEqual(self.client.post(reverse("cancel_slot",args=[lesson.pk])).status_code,404)
        self.client.force_login(student)
        self.client.post(reverse("book_slot",args=[second.pk]), {"move":first.pk})
        student.refresh_from_db()
        lesson.refresh_from_db()
        self.assertEqual(student.balance,60)
        self.assertEqual(lesson.date_time,second.start)
        self.assertEqual(Notice.objects.filter(reminder=True).count(),4)
        self.assertContains(self.client.get(reverse("calendar"), {"date":day}), "Отменить с возвратом")
        self.client.post(reverse("cancel_slot",args=[lesson.pk]))
        self.assertEqual(self.client.post(reverse("cancel_slot",args=[lesson.pk])).status_code,404)
        student.refresh_from_db()
        teacher.refresh_from_db()
        self.assertEqual((student.balance,teacher.balance),(100,100))
        self.assertFalse(Notice.objects.filter(reminder=True).exists())
        self.assertEqual(Slot.objects.filter(lesson=None).count(),2)

    def test_attachment_access(self):
        a, b, c = self.users
        self.client.force_login(a)
        result = self.client.post(reverse("send_message", args=[b.pk]),
                                  {"file": SimpleUploadedFile("lesson.txt", b"homework")})
        url = result.json()["message"]["file"]
        upload = Message.objects.get().file
        self.addCleanup(upload.delete, save=False)
        self.client.force_login(b)
        self.assertEqual(b"".join(self.client.get(url).streaming_content), b"homework")
        self.client.force_login(c)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_catalog_query_budget(self):
        a, b, _ = self.users
        subject = Subject.objects.create(name="Физика")
        Review.objects.create(teacher=a, reviewer=b, rating=5, text="Отлично")
        for i in range(10):
            Announcement.objects.create(user=a, subject=subject, description=str(i), is_approved=True)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("catalog2_home"))
        self.assertContains(response, "Отлично")
        self.assertLessEqual(len(queries), 4)

    def test_recharge_and_login(self):
        _, b, _ = self.users
        b.set_password("Test-account-492")
        b.save(update_fields=["password"])
        client = Client(enforce_csrf_checks=True)
        client.get("/")
        data = {"email": b.email, "password": "Test-account-492"}
        self.assertEqual(client.post("/login/", data, content_type="application/json").status_code, 403)
        result = client.post("/login/", data, content_type="application/json",
                             HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
        self.assertTrue(result.json()["success"])
        client.post("/profile/recharge/", {"amount": 500}, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
        b.refresh_from_db()
        self.assertEqual(b.balance, 100)

    async def test_video_lifecycle(self):
        a, b, c = self.users
        lesson = await Lesson.objects.acreate(teacher=a, student=b, topic="Урок", status="scheduled",
            duration=timedelta(hours=1), date_time=timezone.now())
        await self.async_client.aforce_login(a)
        response = await self.async_client.post(reverse("start_lesson", args=[b.pk, lesson.pk]))
        room = response.url.split("roomID=")[1]
        def video(i):
            return WebsocketCommunicator(application, f"/ws/videocall/{room}/",
                headers=[(b"origin", b"http://localhost"), (b"cookie", self.cookies[i])])
        guest, student = video(2), video(1)
        self.assertEqual(await guest.connect(), (False, 4403))
        await guest.disconnect()
        self.assertTrue((await student.connect())[0])
        await self.async_client.post(reverse("end_lesson", args=[b.pk, lesson.pk]))
        self.assertEqual((await student.receive_output())["code"], 4001)
        await student.disconnect()
