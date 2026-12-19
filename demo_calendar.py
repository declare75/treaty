"""Seed the local demo schedule without changing balances or existing bookings."""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from chat.calendar import busy, inform
from chat.models import CustomUser, Lesson, Slot


@transaction.atomic
def populate():
    if not settings.DEBUG or settings.SETTINGS_MODULE != "treatyproj.fresh":
        raise RuntimeError("Demo database only")
    now = timezone.localtime()
    teachers = CustomUser.objects.filter(email__endswith="@example.test", is_teacher=True)
    for teacher in teachers:
        post = teacher.prepods.filter(is_approved=True).select_related("subject").first()
        if not post or not post.subject:
            continue
        price = int(post.description.split(" ₽")[0].split()[-1])
        for day in range(9):
            for hour in (11, 14, 17):
                start = (now + timedelta(days=day)).replace(hour=hour, minute=0, second=0, microsecond=0)
                if start > now and not busy([teacher.pk], start, timedelta(hours=1)):
                    Slot.objects.create(teacher=teacher, start=start, topic=post.subject.name, price=price)
    for lesson in Lesson.objects.filter(teacher__in=teachers, student__email__endswith="@example.test",
                                        date_time__gt=now, status__in=["scheduled", "pending"], notices=None):
        inform(lesson, "Занятие в расписании" if lesson.status == "scheduled" else "Приглашение на урок")


populate()
