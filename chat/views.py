from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponseRedirect
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db.models import Q
from django.urls import reverse
from django.contrib import messages
from django.db import transaction
from datetime import timedelta, datetime
import secrets
from django.http import FileResponse, Http404
from django.views.decorators.cache import never_cache
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from decimal import Decimal, InvalidOperation
from .models import Message, Lesson, CustomUser
import os
from django.db.models import Case, When, F, Max, Count
from django.views.decorators.http import require_POST
from .realtime import history, message_data, MAX_TEXT, PAGE
from .calendar import inform, busy, lock_users
from . import billing


@login_required
@never_cache
def attachment(request, pk, name):
    msg = get_object_or_404(Message.objects.filter(Q(sender=request.user) | Q(receiver=request.user)), pk=pk)
    if not msg.file or os.path.basename(msg.file.name) != name:
        raise Http404
    try:
        stream = msg.file.open("rb")
    except FileNotFoundError:
        raise Http404
    inline = name.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".mp4", ".webm", ".ogg"))
    response = FileResponse(stream, filename=name, as_attachment=not inline)
    if msg.voice:
        response["Content-Type"] = "audio/webm"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


def chat_list_view(request):
    if not request.user.is_authenticated:
        messages.warning(
            request,
            'Чтобы увидеть данную страницу, необходимо авторизоваться.',
        )
        return redirect('home')
    user = request.user

    if request.method == "POST":
        receiver = CustomUser.objects.filter(email=request.POST.get("email"), is_active=True).first()
        if not receiver:
            return JsonResponse({"error": "Пользователь с таким email не найден."})
        return JsonResponse({"redirect_url": reverse("chat_view", args=[receiver.id])})

    last_ids = Message.objects.filter(Q(sender=user) | Q(receiver=user)).annotate(
        peer=Case(When(sender=user, then=F("receiver_id")), default=F("sender_id"))
    ).values("peer").annotate(latest=Max("id")).values("latest")
    latest = Message.objects.filter(pk__in=last_ids).select_related("sender", "receiver").order_by("-id")
    chat_data = [
        {"chat_user": m.receiver if m.sender_id == user.pk else m.sender, "last_message": m}
        for m in latest
    ]
    counts = dict(Message.objects.filter(receiver=user,seen=False,deleted=False).values("sender_id")
                  .annotate(n=Count("pk")).values_list("sender_id","n"))
    for chat in chat_data:
        chat["count"] = counts.get(chat["chat_user"].pk,0)
    return render(request, "desktop/inbox.html", {"chat_data": chat_data})


@login_required
def chat_view(request, receiver_id):
    if request.method == "POST":
        return send_message(request, receiver_id)
    receiver = get_object_or_404(CustomUser, id=receiver_id, is_active=True)
    rows = list(history(request.user.pk, receiver_id).reverse()[:PAGE + 1])
    return render(request, "desktop/chat.html", {
        "receiver": receiver,
        "initial_messages": [message_data(m) for m in reversed(rows[:PAGE])],
        "pins":[message_data(m) for m in history(request.user.pk,receiver_id).filter(pinned=True)],
        "has_older": len(rows) > PAGE,
    })


@login_required
def send_message(request, receiver_id):
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Метод не разрешен"}, status=405)

    receiver = get_object_or_404(CustomUser, id=receiver_id, is_active=True)
    content = request.POST.get("content", "").strip()
    if len(content) > MAX_TEXT or "\0" in content:
        return JsonResponse({"success": False, "error": "Недопустимый текст или более 4000 символов"}, status=400)
    file = request.FILES.get("file")

    if not (content or file):
        return JsonResponse({"success": False, "error": "Сообщение пустое"}, status=400)


    if file:
        allowed_extensions = ['jpg', 'jpeg', 'png', 'gif', 'mp4', 'webm', 'ogg', 'txt', 'docx', 'doc', 'pdf']
        extension = os.path.splitext(file.name)[1][1:].lower()
        if extension not in allowed_extensions:
            return JsonResponse({"success": False, "error": "Недопустимый тип файла"}, status=400)
        if file and file.size > 10 * 1024 * 1024:  # 10MB
            return JsonResponse({"success": False, "error": "Файл слишком большой"}, status=400)

    reply = None
    if request.POST.get("reply"):
        ref = request.POST["reply"]
        if not ref.isdecimal() or len(ref)>18:
            raise Http404
        reply = get_object_or_404(history(request.user.pk,receiver_id),pk=ref,deleted=False)
    voice = bool(file and extension=="webm" and request.POST.get("voice") == "1")
    message = Message.objects.create(sender=request.user, receiver=receiver, content=content, file=file,
                                     reply=reply,voice=voice)
    return JsonResponse({"success": True, "message": message_data(message)})


@login_required
@require_POST
@transaction.atomic
def manage_message(request,pk):
    msg = get_object_or_404(Message.objects.select_for_update().filter(
        Q(sender=request.user)|Q(receiver=request.user)),pk=pk,deleted=False)
    action = request.POST.get("action")
    if action == "pin":
        msg.pinned = not msg.pinned
    elif msg.sender_id != request.user.pk:
        raise Http404
    elif action == "delete":
        msg.deleted = True
        msg.pinned = False
        msg.content = "Сообщение удалено"
        msg.reply = None
        if msg.file:
            path,storage = msg.file.name,msg.file.storage
            msg.file = None
            transaction.on_commit(lambda: storage.delete(path), robust=True)
    elif action == "edit":
        content = request.POST.get("content","").strip()
        if not 0 < len(content) <= MAX_TEXT or "\0" in content:
            return JsonResponse({"error":"Введите от 1 до 4000 символов"},status=400)
        msg.content = content
        msg.edited = True
    else:
        raise Http404
    msg.save()
    return JsonResponse({"success":True})


@login_required
@transaction.atomic
def schedule_lesson(request, receiver_id):
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Метод не разрешен"}, status=405)

    if not request.user.is_teacher:
        return JsonResponse({"success": False, "error": "Только преподаватели могут создавать занятия"}, status=403)

    receiver = get_object_or_404(CustomUser.objects.exclude(pk=request.user.pk), id=receiver_id, is_active=True)
    date_time = request.POST.get("date_time")
    duration = request.POST.get("duration")
    topic = request.POST.get("topic")
    price = request.POST.get("price")


    try:
        price = price.replace(" ₽", "").strip()
        price = Decimal(price)
        if not price.is_finite() or price > Decimal("99999999.99") or price != price.quantize(Decimal("0.01")):
            raise ValueError
    except (ValueError, AttributeError, InvalidOperation):
        return JsonResponse({"success": False, "error": "Введите корректную стоимость"}, status=400)

    if price <= 0:
        return JsonResponse({"success": False, "error": "Стоимость должна быть больше нуля"}, status=400)
    try:

        date_time_obj = datetime.strptime(date_time, '%Y-%m-%dT%H:%M')
        date_time_obj = timezone.make_aware(date_time_obj, timezone.get_current_timezone())

        length = datetime.strptime(duration, "%H:%M")
        duration_obj = timedelta(hours=length.hour, minutes=length.minute)

        if not topic or len(topic) > 255 or duration_obj <= timedelta(0):
            raise ValueError("Проверьте тему и длительность")
    except (TypeError, ValueError, OverflowError):
        return JsonResponse({"success": False, "error": "Проверьте параметры занятия"}, status=400)

    if date_time_obj <= timezone.now() or busy([request.user.pk, receiver_id], date_time_obj, duration_obj):
        return JsonResponse({"success": False, "error": "Выберите свободное время в будущем."}, status=400)
    lesson = Lesson.objects.create(
        date_time=date_time_obj,
        duration=duration_obj,
        topic=topic,
        teacher=request.user,
        student=receiver,
        status="pending",
        price=price,
    )
    inform(lesson, "Приглашение на урок")
    Message.objects.create(sender=request.user, receiver=receiver, content=(
        f"Для Вас назначено новое занятие! Тема: {lesson.topic}\n"
        f"Дата: {date_time_obj:%Y.%m.%d %H:%M}. Длительность: {duration_obj}. Стоимость: {price} ₽"
    ))
    return JsonResponse({"success": True})


@login_required
@require_POST
@transaction.atomic
def confirm_lesson(request, receiver_id, lesson_id):
    lock_users(request.user.pk, receiver_id)
    lesson = get_object_or_404(Lesson.objects.select_for_update(), pk=lesson_id,
                               student=request.user, teacher_id=receiver_id, status="pending")
    if lesson.date_time <= timezone.now() or busy([request.user.pk, receiver_id], lesson.date_time, lesson.duration):
        messages.error(request, "Это время уже недоступно. Договоритесь о другом времени.")
        return redirect("chat_view", receiver_id=receiver_id)
    if not billing.reserve(lesson):
        return redirect(reverse("chat_view", args=[receiver_id]) + "?error=balance")
    lesson.status = "scheduled"
    lesson.save()
    inform(lesson, "Занятие подтверждено")
    Message.objects.create(sender=request.user, receiver=lesson.teacher,
                           content=f"Занятие на тему {lesson.topic} подтверждено и запланировано")
    return redirect("chat_view", receiver_id=receiver_id)


@login_required
@require_POST
@transaction.atomic
def decline_lesson(request, receiver_id, lesson_id):
    lesson = get_object_or_404(Lesson.objects.select_for_update(), pk=lesson_id,
                               student=request.user, teacher_id=receiver_id, status="pending")
    lesson.status = "declined"
    lesson.save()
    inform(lesson, "Приглашение отклонено")
    Message.objects.create(sender=request.user, receiver=lesson.teacher,
                           content=f"Занятие на тему '{lesson.topic}' отклонено.")
    return redirect("chat_view", receiver_id=receiver_id)


@login_required
@require_POST
@transaction.atomic
def start_lesson(request, receiver_id, lesson_id):
    lesson = get_object_or_404(Lesson.objects.select_for_update(), pk=lesson_id,
                               teacher=request.user, student_id=receiver_id, status="scheduled")
    if hasattr(lesson,"hold") and not lesson.date_time <= timezone.now() < lesson.date_time + lesson.duration:
        messages.error(request, "Начать оплаченный урок можно в запланированное время.")
        return redirect("chat_view",receiver_id=receiver_id)
    lesson.status = "in_progress"
    room_id = secrets.token_hex(16)
    lesson.call_link = reverse('videocall:main') + f'?roomID={room_id}'
    lesson.save()
    inform(lesson, "Урок начался")
    Message.objects.create(sender=request.user, receiver=lesson.student,
                           content=f"Занятие на тему '{lesson.topic}' началось.")
    return HttpResponseRedirect(lesson.call_link)


@login_required
@require_POST
@transaction.atomic
def end_lesson(request, receiver_id, lesson_id):
    lesson = get_object_or_404(Lesson.objects.select_for_update(), pk=lesson_id,
                               teacher=request.user, student_id=receiver_id, status="in_progress")
    lesson.status = "completed"
    room_id = (lesson.call_link or "").split("roomID=")[-1]
    if room_id:
        transaction.on_commit(lambda: async_to_sync(get_channel_layer().group_send)(
            f"videocall_{room_id}", {"type": "room.closed"}), robust=True)
    lesson.call_link = None
    lesson.save()
    inform(lesson, "Урок завершён")
    billing.completed(lesson)
    Message.objects.create(sender=request.user, receiver=lesson.student,
                           content=f"Занятие на тему '{lesson.topic}' завершено.")
    return redirect("chat_view", receiver_id=receiver_id)
