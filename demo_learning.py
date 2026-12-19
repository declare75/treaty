"""Extend the isolated Treaty demo without resetting any existing accounts."""
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from chat.calendar import busy, HOUR
from chat.models import CustomUser, Lesson, Homework, Operation, Slot

if not settings.DEBUG or settings.SETTINGS_MODULE != "treatyproj.fresh":
    raise RuntimeError("Demo only")

with transaction.atomic():
    teacher=CustomUser.objects.get(email="teacher@example.test")
    student=CustomUser.objects.get(email="student@example.test")
    now=timezone.localtime()
    for i in range(12):
        day=now+timedelta(days=1,weeks=i)
        for hour in (10,15):
            start=day.replace(hour=hour,minute=0,second=0,microsecond=0)
            if not busy([teacher.pk],start,HOUR):
                Slot.objects.create(teacher=teacher,topic="Математика",start=start,price=900,trial=hour==10)
    for lesson in Lesson.objects.filter(teacher=teacher,status="completed",student__email__endswith="@example.test"):
        # Record historical demo earnings already included in the opening balance.
        Operation.objects.get_or_create(user=teacher,lesson=lesson,kind="earning",
            defaults={"amount":lesson.price*9/10})
        if lesson.student_id==student.pk:
            Homework.objects.get_or_create(lesson=lesson,assignment="Решите уравнение x² − 5x + 6 = 0.",
                defaults={"due":now.date(),"answer":"Корни 2 и 3.","feedback":"Верно! Добавьте проверку подстановкой.","score":95,
                          "teacher_solution":"Разложим на множители: (x − 2)(x − 3) = 0.\nОтвет: 2 и 3."})
            Homework.objects.get_or_create(lesson=lesson,assignment="Найдите все корни уравнения 2x² − 8 = 0 и запишите проверку.",
                defaults={"due":now.date()+timedelta(days=4),
                          "teacher_solution":"Делим на 2: x² = 4. Проверка: 2 · (−2)² − 8 = 0 и 2 · 2² − 8 = 0.\nОтвет: −2 и 2."})
