from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from chat.models import CustomUser, Lesson


@override_settings(ALLOWED_HOSTS=["testserver"], SECURE_SSL_REDIRECT=False)
class WorkbookTests(TestCase):
    def setUp(self):
        self.teacher, self.student, self.other = [
            CustomUser.objects.create(email=f"{n}@example.org", is_teacher=n == 0)
            for n in range(3)]
        self.lesson = Lesson.objects.create(
            teacher=self.teacher, student=self.student, status="in_progress",
            call_link="/videocall/?roomID="+"a"*32, date_time=timezone.now(),
            duration=timedelta(hours=1))
        self.url = f"/videocall/work/{self.lesson.pk}/"
        self.client.force_login(self.teacher)
        self.first = self.post("init").json()["pages"][0]["id"]

    def post(self, action, **data):
        return self.client.post(self.url, {"action":action, **data})

    def test_roles_and_pending_solution(self):
        self.assertEqual(self.post("solution", page=self.first, text="x").status_code, 404)
        self.post("problem", page=self.first, text="2+2")
        self.post("new")
        self.client.force_login(self.student)
        self.assertEqual(self.post("new").status_code, 404)
        self.assertEqual(self.post("hint", page=self.first, text="4").status_code, 404)
        self.assertEqual(self.post("solution", page=self.first, text="4").status_code, 200)
        first, second = self.client.get(self.url).json()["pages"]
        self.assertEqual((first["problem"], first["solution"]), ("2+2", "4"))
        self.assertTrue(second["active"])
        self.assertFalse(second["solution"])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_versions(self):
        buf = BytesIO()
        Image.new("RGB", (1600, 900), "white").save(buf, "PNG")
        def save():
            return self.post("save", page=self.first, version=0,
                             image=SimpleUploadedFile("board.png", buf.getvalue()))
        self.assertEqual(save().json()["version"], 1)
        self.assertEqual(save().status_code, 409)

    def test_pdf_access_after_lesson(self):
        buf = BytesIO()
        frame = Image.new("RGB", (240, 150), "white")
        frame.save(buf, "PDF", save_all=True, append_images=[frame])
        doc = SimpleUploadedFile("examples.pdf", buf.getvalue(), "application/pdf")
        pages = self.post("pdf", pdf=doc).json()["pages"]
        self.assertEqual([p["active"] for p in pages], [False, True, False])
        self.lesson.status = "completed"
        self.lesson.save()
        self.client.force_login(self.student)
        url = f"/videocall/page/{pages[1]['id']}/"
        self.assertEqual(self.client.get(url)["Content-Type"], "image/jpeg")
        self.assertEqual(self.post("solution", page=pages[1]["id"], text="x").status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
