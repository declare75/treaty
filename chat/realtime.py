import json
from os.path import basename
from django.urls import reverse
from django.contrib.auth.signals import user_logged_out
from django.core.cache import cache
from urllib.parse import parse_qs

from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import formats, timezone

from .models import CustomUser, Lesson, Message, PushJob

PAGE = 100
MAX_TEXT = 4000


def room(a, b):
    return f"chat.{min(a, b)}.{max(a, b)}"


def history(a, b):
    return Message.objects.filter(
        Q(sender_id=a, receiver_id=b) | Q(sender_id=b, receiver_id=a)
    ).select_related("sender","reply").order_by("id")


def message_data(msg):
    return {
        "id": msg.pk, "sender": msg.sender_id,
        "sender_name": msg.sender.get_display_name(), "content": msg.content,
        "pinned":msg.pinned, "voice":msg.voice, "edited":msg.edited, "deleted":msg.deleted,
        "reply": {"id":msg.reply_id,"text":msg.reply.content[:140] or "Вложение"} if msg.reply_id else None,
        "timestamp": formats.date_format(timezone.localtime(msg.timestamp), "j F H:i"),
        "file": reverse("attachment", args=[msg.pk, basename(msg.file.name)]) if msg.file else None,
    }


def lesson_data(lesson):
    return {
        "id": lesson.pk, "teacher": lesson.teacher_id, "status": lesson.status,
        "topic": lesson.topic, "price": str(lesson.price), "duration": str(lesson.duration),
        "date_time": formats.date_format(timezone.localtime(lesson.date_time), "j F, H:i"),
        "version": lesson.updated_at.isoformat(), "link": lesson.call_link,
    }


@receiver(post_save, sender=Message)
@receiver(post_save, sender=Lesson)
def publish(sender, instance, created, raw, **kwargs):
    if raw:
        return
    if sender is Message:
        group = room(instance.sender_id, instance.receiver_id)
        payload = {"type": "message" if created else "changed", "data": message_data(instance)}
        if created or instance.deleted:
            uid = instance.receiver_id
            def alert():
                async_to_sync(get_channel_layer().group_send)(f"activity.{uid}",{"type":"inbox.changed"})
                if created and not cache.get(f"online:{uid}") and instance.receiver.subscriptions.exists():
                    PushJob.objects.create(user_id=uid,title="Новое сообщение в Treaty",
                        path=reverse("chat_view",args=[instance.sender_id]))
            transaction.on_commit(alert,robust=True)
    else:
        group = room(instance.teacher_id, instance.student_id)
        payload = {"type": "lesson", "data": lesson_data(instance)}
    event = {"type": "chat.event", "payload": payload}
    transaction.on_commit(lambda: async_to_sync(get_channel_layer().group_send)(group, event), robust=True)


@receiver(user_logged_out)
def close_session(sender, request, **kwargs):
    if request and request.session.session_key:
        async_to_sync(get_channel_layer().group_send)(
            f"session.{request.session.session_key}", {"type": "session.closed"})


class ActivityConsumer(JsonWebsocketConsumer):
    group = None

    def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            return self.close(4401)
        self.uid = user.pk
        self.group = f"activity.{self.uid}"
        self.session = f"session.{self.scope['session'].session_key}"
        for group in (self.group,self.session):
            async_to_sync(self.channel_layer.group_add)(group,self.channel_name)
        self.accept()
        self.heartbeat()
        self.inbox_changed({})

    def heartbeat(self):
        cache.set(f"online:{self.uid}",True,45)

    def receive(self,text_data=None,bytes_data=None,**kwargs):
        if text_data == "ping":
            self.heartbeat()

    def inbox_changed(self,event):
        self.send_json({"unread":Message.objects.filter(receiver_id=self.uid,seen=False,deleted=False).count()})

    def session_closed(self,event):
        self.close(4401)

    def disconnect(self,code):
        if self.group:
            for group in (self.group,self.session):
                async_to_sync(self.channel_layer.group_discard)(group,self.channel_name)


class ChatConsumer(JsonWebsocketConsumer):
    group = None

    def connect(self):
        self.user = self.scope["user"]
        self.peer = self.scope["url_route"]["kwargs"]["peer"]
        if not self.user.is_authenticated:
            return self.close(4401)
        if self.peer >= 2**63 or not CustomUser.objects.filter(pk=self.peer, is_active=True).exists():
            return self.close(4404)
        try:
            query = parse_qs(self.scope["query_string"], max_num_fields=4)
        except ValueError:
            return self.close(4400)
        cursor = query.get(b"after", [b"0"])[0]
        if not cursor.isdigit() or len(cursor) > 19 or int(cursor) >= 2**63:
            return self.close(4400)
        uid = self.user.pk
        self.group = room(uid, self.peer)
        self.session_group = f"session.{self.scope['session'].session_key}"
        async_to_sync(self.channel_layer.group_add)(self.session_group, self.channel_name)
        # Subscribe before reading the gap; the browser deduplicates by ID.
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        self.accept()
        gap = list(history(uid, self.peer).filter(pk__gt=int(cursor))[:PAGE + 1])
        if len(gap) > PAGE:
            self.send_json({"type": "reload"})
            return
        for msg in gap:
            self.send_json({"type": "message", "data": message_data(msg)})
        lessons = Lesson.objects.filter(
            Q(teacher_id=uid, student_id=self.peer) | Q(teacher_id=self.peer, student_id=uid)
        ).exclude(status="declined").order_by("date_time")
        self.send_json({"type": "lessons", "data": [lesson_data(x) for x in lessons]})

    def disconnect(self, code):
        if self.group:
            async_to_sync(self.channel_layer.group_discard)(self.group, self.channel_name)
            async_to_sync(self.channel_layer.group_discard)(self.session_group, self.channel_name)

    def session_closed(self, event):
        self.close(4401)

    def chat_event(self, event):
        self.send_json(event["payload"])

    def chat_typing(self,event):
        if event["user"] == self.peer:
            self.send_json({"type":"typing"})

    def receive(self, text_data=None, bytes_data=None, **kwargs):
        key = f"chat-rate:{self.user.pk}"
        if not cache.add(key, 1, 10) and cache.incr(key) > 30:
            return self.send_json({"type": "error", "error": "Слишком часто. Подождите 10 секунд."})
        if not text_data or len(text_data) > 25000:
            return self.close(4400)
        try:
            data = json.loads(text_data)
        except (ValueError, RecursionError):
            return self.close(4400)
        if not isinstance(data, dict):
            return self.close(4400)
        if data.get("type") == "presence":
            return self.send_json({"type":"presence","data":bool(cache.get(f"online:{self.peer}"))})
        if data.get("type") == "typing":
            return async_to_sync(self.channel_layer.group_send)(self.group,
                {"type":"chat.typing","user":self.user.pk})
        if data.get("type") == "read":
            last = data.get("id")
            if type(last) is int and 0 < last < 2**63 and Message.objects.filter(receiver_id=self.user.pk,
                    sender_id=self.peer,seen=False,pk__lte=last).update(seen=True):
                async_to_sync(self.channel_layer.group_send)(f"activity.{self.user.pk}",{"type":"inbox.changed"})
            return
        if data.get("type") == "older":
            before = data.get("before")
            if type(before) is not int or not 0 < before < 2**63:
                return self.close(4400)
            rows = history(self.user.pk, self.peer).filter(pk__lt=before).reverse()[:PAGE]
            self.send_json({"type": "older", "data": [message_data(m) for m in rows]})
            return
        text = data.get("content")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT or "\0" in text:
            return self.send_json({"type": "error", "error": "Введите от 1 до 4000 символов"})
        reply = None
        if data.get("reply"):
            ref = data["reply"]
            if type(ref) is not int or not 0 < ref < 2**63:
                return self.close(4400)
            reply = history(self.user.pk,self.peer).filter(pk=ref,deleted=False).first()
            if not reply:
                return self.send_json({"type":"error","error":"Исходное сообщение недоступно"})
        msg = Message.objects.create(sender=self.user, receiver_id=self.peer, content=text.strip(),reply=reply)
        self.send_json({"type": "ack", "data": message_data(msg)})
