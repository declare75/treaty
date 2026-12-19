from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.test import Client, TransactionTestCase, override_settings
from django.utils import timezone
from openpyxl import load_workbook
import pyotp

from catalog2.models import Announcement, Review
from chat import billing
from chat.models import Audit, Hold, Promo, Slot, TeacherRequest, Terms, Ticket
from treatyproj.asgi import application
from main.models import CustomUser
from main.security import cipher


@override_settings(ALLOWED_HOSTS=["localhost", "testserver"], SECURE_SSL_REDIRECT=False,
                   CHANNEL_LAYERS={"default":{"BACKEND":"channels.layers.InMemoryChannelLayer"}})
class OfficeTests(TransactionTestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create(email="team@example.org", role="admin")
        self.mod = CustomUser.objects.create(email="mod@example.org", role="moderator")
        self.member = CustomUser.objects.create(email="member@example.org", balance=100)
        self.tutor = CustomUser.objects.create(email="tutor@example.org", is_teacher=True)
        self.client.force_login(self.member)
        self.staff = Client()
        self.staff.force_login(self.admin)

    def test_scoped_moderation(self):
        item = TeacherRequest.objects.create(user=self.member, subject="History")
        path = f"/office/moderation/{item.pk}/"
        data = {"action":"approve", "tab":"applications"}
        self.assertEqual(self.client.post(path, data).status_code, 404)
        self.staff.force_login(self.mod)
        self.assertEqual(self.staff.get("/office/export.xlsx").status_code, 404)
        self.assertEqual(self.staff.post(path, data).status_code, 302)
        self.member.refresh_from_db()
        self.assertTrue(self.member.verified and self.member.is_teacher)
        Announcement.objects.create(user=self.tutor, is_approved=True)
        review = Review.objects.create(teacher=self.tutor, reviewer=self.member,
                                       text="Test review", rating=4)
        self.assertContains(self.client.get("/catalog2/"), review.text)
        self.staff.post(f"/office/moderation/{review.pk}/", {"action":"reject", "tab":"reviews"})
        self.assertNotContains(self.client.get("/catalog2/"), review.text)
        self.assertEqual(Audit.objects.filter(actor=self.mod).count(), 2)

    def test_booking_keeps_original_commission(self):
        Promo.objects.create(code="SAVE", percent=20, expires=timezone.localdate())
        Terms.objects.create(pk=1, commission=15)
        for day in [1, 2]:
            slot = Slot.objects.create(teacher=self.tutor, topic="History", price=50,
                                       start=timezone.now()+timedelta(days=day))
            self.client.post(f"/chats/calendar/{slot.pk}/book/", {"promo":"save"})
        hold = Hold.objects.get()
        self.assertEqual(hold.amount, 40)
        hold.lesson.status = "completed"
        hold.lesson.save()
        Terms.objects.update(commission=30)
        hold.release_at = timezone.now()
        hold.save()
        self.assertTrue(billing.settle(hold.pk))
        self.assertFalse(billing.settle(hold.pk))
        self.tutor.refresh_from_db()
        self.assertEqual(self.tutor.balance, 34)
        res = self.staff.get("/office/export.xlsx")
        sheet = load_workbook(BytesIO(b"".join(res.streaming_content))).active
        self.assertEqual({sheet["G2"].value, sheet["G3"].value}, {-40, 34})

    def test_ban_revokes_sessions(self):
        self.assertEqual(self.client.get("/security/").status_code, 200)
        path = f"/office/users/{self.member.pk}/"
        self.staff.post(path, {"action":"ban", "days":"1", "reason":"Spam"})
        self.staff.post(path, {"action":"unblock"})
        self.assertEqual(self.client.get("/security/").status_code, 302)

    def test_totp_once(self):
        otp = pyotp.TOTP(pyotp.random_base32())
        self.member.otp_secret = cipher().encrypt(otp.secret.encode()).decode()
        password = "test-password-only"
        self.member.set_password(password)
        self.member.save()
        data = {"email":self.member.email, "password":password}
        def attempt():
            return Client().post("/login/", data, content_type="application/json").json()
        self.assertTrue(attempt()["otp"])
        instant = int(timezone.now().timestamp())
        with patch("main.security.time.time", return_value=instant):
            data["otp"] = otp.at(instant)
            self.assertTrue(attempt()["success"])
            self.assertFalse(attempt()["success"])

    async def test_private_ticket_and_live_reply(self):
        ticket = await Ticket.objects.acreate(author=self.member, subject="Question")
        path = f"/support/{ticket.pk}/"
        def ws(client):
            return WebsocketCommunicator(application, f"/ws/ticket/{ticket.pk}/", headers=[
                (b"origin", b"http://localhost"),
                (b"cookie", client.cookies.output(header="").strip().encode())])
        outsider = Client()
        await database_sync_to_async(outsider.force_login)(self.mod)
        self.assertEqual((await database_sync_to_async(outsider.get)(path)).status_code, 404)
        denied = ws(outsider)
        self.assertEqual(await denied.connect(), (False, 4403))
        await denied.disconnect()
        user = ws(self.client)
        self.assertTrue((await user.connect())[0])
        await database_sync_to_async(self.staff.post)(path, {"text":"Answer"})
        self.assertEqual((await user.receive_json_from())["text"], "Answer")
        await user.disconnect()
