from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.http import Http404
from chat.models import Lesson, Homework
import os
import json
from django.db.models import Q
import re


def active_lesson(user, room_id):
    if not user.is_authenticated or not re.fullmatch(r"[a-f0-9]{32}", room_id):
        return Lesson.objects.none()
    return Lesson.objects.filter(
        Q(teacher=user) | Q(student=user), status="in_progress",
        call_link=f"/videocall/?roomID={room_id}",
    )


def can_join(user, room_id):
    return active_lesson(user, room_id).exists()


@login_required
def main_view(request):

    room_id = request.GET.get('roomID', '')

    lesson = active_lesson(request.user, room_id).select_related("student", "teacher").first()
    if not lesson:
        raise Http404

    peer = lesson.student if lesson.teacher_id == request.user.pk else lesson.teacher
    tasks = Homework.objects.filter(lesson__teacher_id=lesson.teacher_id,
        lesson__student_id=lesson.student_id).order_by("-pk").values("assignment","due")[:30]
    context = {
        'room_id': room_id,
        'lesson': lesson,
        'peer': peer,
        'minutes': int(lesson.duration.total_seconds() // 60),
        'user': request.user,
        'room_tasks':tasks,
        'ice':json.loads(os.getenv("TREATY_ICE_SERVERS","[]")),
    }
    return render(request, 'videocall/room.html', context)
