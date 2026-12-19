from django.db import models
import uuid
from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.files.storage import FileSystemStorage

CustomUser = get_user_model()


def private_storage():
    return FileSystemStorage(location=settings.BASE_DIR / "private")


class Message(models.Model):
    sender = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="sent_messages"
    )
    receiver = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="received_messages"
    )
    content = models.TextField()
    reply = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True)
    edited = models.BooleanField(default=False)
    deleted = models.BooleanField(default=False)
    pinned = models.BooleanField(default=False)
    voice = models.BooleanField(default=False)
    seen = models.BooleanField(default=False, db_index=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    file = models.FileField(storage=private_storage, upload_to="message_files/", null=True, blank=True)

    def __str__(self):
        return f"Message from {self.sender} to {self.receiver} at {self.timestamp}"

    class Meta:
        indexes = [
            models.Index(fields=['sender', 'receiver', 'timestamp']),
            models.Index(fields=['receiver', 'sender', 'timestamp']),
            models.Index(fields=['id']),
        ]


class Lesson(models.Model):
    date_time = models.DateTimeField()
    duration = models.DurationField()
    topic = models.CharField(max_length=255)
    student = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="lessons_as_student"
    )
    teacher = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="lessons_as_teacher"
    )
    status = models.CharField(
        max_length=20,
        choices=[
            ('pending', 'Ожидает подтверждения'),
            ('scheduled', 'Запланировано'),
            ('in_progress', 'В процессе'),
            ('completed', 'Завершено'),
            ('declined', 'Отклонено'),
        ],
        default='pending',
    )
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    call_link = models.CharField(max_length=255, blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Lesson on {self.topic} at {self.date_time.strftime('%Y-%m-%d %H:%M')}"

    @staticmethod
    def has_completed_lesson(student, teacher):
        return Lesson.objects.filter(
            student=student, teacher=teacher, status="completed"
        )


class Slot(models.Model):
    teacher = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="availability")
    start = models.DateTimeField(db_index=True)
    trial = models.BooleanField(default=False)
    topic = models.CharField(max_length=100)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    lesson = models.OneToOneField(Lesson, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="reservation")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["teacher", "start"], name="unique_teacher_time"),
            models.CheckConstraint(condition=models.Q(price__gt=0), name="positive_slot_price"),
        ]


class Notice(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="notices")
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="notices")
    title = models.CharField(max_length=100)
    due = models.DateTimeField()
    reminder = models.BooleanField(default=False)
    read = models.BooleanField(default=False)
    pushed = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["user", "due"])]


class Enrollment(models.Model):
    teacher = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="roster")
    student = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="tutors")
    favorite = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["teacher","student"], name="teacher_student_pair")]


class Homework(models.Model):
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="tasks")
    assignment = models.TextField()
    teacher_solution = models.TextField(blank=True)
    due = models.DateField()
    answer = models.TextField(blank=True)
    feedback = models.TextField(blank=True)
    score = models.PositiveSmallIntegerField(null=True)


class Notebook(models.Model):
    lesson = models.OneToOneField(Lesson, on_delete=models.CASCADE, related_name="notebook")
    text = models.TextField(blank=True)
    drawing = models.FileField(storage=private_storage, upload_to="boards/", blank=True)
    updated = models.DateTimeField(auto_now=True)


class Package(models.Model):
    teacher = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name="sold_packages")
    student = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name="packages")
    topic = models.CharField(max_length=100)
    quantity = models.PositiveSmallIntegerField()
    remaining = models.PositiveSmallIntegerField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    purchased = models.DateTimeField(auto_now_add=True)


class Hold(models.Model):
    commission = models.PositiveSmallIntegerField(default=10)
    lesson = models.OneToOneField(Lesson, on_delete=models.PROTECT, related_name="hold")
    package = models.ForeignKey(Package, on_delete=models.PROTECT, null=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=16, default="held", choices=[
        ("held","В резерве"), ("disputed","Спор"), ("released","Выплачено"), ("returned","Возвращено")])
    dispute = models.TextField(blank=True)
    release_at = models.DateTimeField(null=True)


class Operation(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name="operations")
    kind = models.CharField(max_length=32, choices=[
        ("payment","Пополнение"), ("withdraw","Вывод"), ("reserve","Бронь"),
        ("refund","Возврат"), ("earning","Доход"), ("bundle","Абонемент")])
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    created = models.DateTimeField(auto_now_add=True)
    key = models.UUIDField(unique=True, default=uuid.uuid4)
    external = models.CharField(max_length=128, unique=True, null=True, blank=True)
    status = models.CharField(max_length=12, default="done", choices=[
        ("pending","В обработке"), ("done","Проведено"), ("canceled","Отменено")])
    lesson = models.ForeignKey(Lesson, null=True, on_delete=models.PROTECT)


class BrowserPush(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="subscriptions")
    endpoint = models.URLField(unique=True, max_length=2048)
    keys = models.JSONField()


class PushJob(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    title = models.CharField(max_length=100)
    path = models.CharField(max_length=200)
    created = models.DateTimeField(auto_now_add=True)


class BoardPage(models.Model):
    lesson = models.ForeignKey(Lesson,on_delete=models.CASCADE,related_name="pages")
    title = models.CharField(max_length=100)
    active = models.BooleanField(default=False)
    picture = models.BinaryField(blank=True,default=bytes)
    version = models.PositiveIntegerField(default=0)
    problem = models.TextField(blank=True)
    solution = models.TextField(blank=True)
    hint = models.TextField(blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["lesson"],condition=models.Q(active=True),name="current_sheet")]


class TeacherRequest(models.Model):
    user = models.OneToOneField(CustomUser,on_delete=models.CASCADE,related_name="application")
    education = models.CharField(max_length=300)
    experience = models.CharField(max_length=300)
    subject = models.CharField(max_length=100)
    document = models.FileField(storage=private_storage,upload_to="qualifications/")
    status = models.CharField(max_length=12,default="pending",choices=[
        ("pending","На проверке"),("approved","Одобрена"),("rejected","Отклонена")])
    reason = models.TextField(blank=True)
    submitted = models.DateTimeField(auto_now=True)


class Ticket(models.Model):
    author = models.ForeignKey(CustomUser,on_delete=models.PROTECT,related_name="tickets")
    target = models.ForeignKey(CustomUser,null=True,on_delete=models.PROTECT,related_name="reports")
    lesson = models.ForeignKey(Lesson,null=True,on_delete=models.PROTECT)
    subject = models.CharField(max_length=150)
    closed = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)


class Reply(models.Model):
    ticket = models.ForeignKey(Ticket,on_delete=models.CASCADE,related_name="replies")
    sender = models.ForeignKey(CustomUser,on_delete=models.PROTECT)
    text = models.TextField()
    created = models.DateTimeField(auto_now_add=True)


class Audit(models.Model):
    actor = models.ForeignKey(CustomUser,on_delete=models.PROTECT,related_name="decisions")
    target = models.ForeignKey(CustomUser,null=True,on_delete=models.PROTECT,related_name="decisions_received")
    action = models.CharField(max_length=180)
    detail = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    warning = models.BooleanField(default=False)


class Terms(models.Model):
    commission = models.PositiveSmallIntegerField(default=10)


class Promo(models.Model):
    code = models.CharField(max_length=32,unique=True)
    percent = models.PositiveSmallIntegerField()
    expires = models.DateField()
    active = models.BooleanField(default=True)


class Redemption(models.Model):
    promo = models.ForeignKey(Promo,on_delete=models.PROTECT)
    student = models.ForeignKey(CustomUser,on_delete=models.PROTECT)
    lesson = models.OneToOneField(Lesson,on_delete=models.PROTECT)
    discount = models.DecimalField(max_digits=10,decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["promo","student"],name="single_coupon")]
