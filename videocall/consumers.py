import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from .views import can_join

class ChatConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.room_id = self.scope['url_route']['kwargs']['roomID']
        self.room_group_name = f'videocall_{self.room_id}'
        self.user = self.scope['user']

        # Проверяем, является ли пользователь участником занятия
        if not await database_sync_to_async(can_join)(self.user, self.room_id):
            await self.close(4403)
            return

        self.session_group = f"session.{self.scope['session'].session_key}"
        await self.channel_layer.group_add(self.session_group, self.channel_name)

        await self.channel_layer.group_add(
            self.room_group_name,
            self.channel_name
        )
        await self.accept()

    async def disconnect(self, close_code):
        if not hasattr(self, "session_group"):
            return
        await self.channel_layer.group_discard(self.session_group, self.channel_name)
        await self.channel_layer.group_discard(
            self.room_group_name,
            self.channel_name
        )
        await self.broadcast("left", {})

    async def room_closed(self, event):
        await self.close(4001)

    async def session_closed(self, event):
        await self.close(4401)

    async def room_work(self,event):
        await self.send(text_data=json.dumps({"action":"work","message":event["data"]}))

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data or len(text_data) > 131072:
            return await self.close(4400)
        try:
            receive_dict = json.loads(text_data)
        except (ValueError, RecursionError):
            return await self.close(4400)
        if not isinstance(receive_dict, dict) or not isinstance(receive_dict.get("message"), dict):
            return await self.close(4400)
        message = receive_dict['message']
        action = receive_dict.get('action')


        if action in ("hello", "ready", "offer", "answer", "candidate"):
            await self.broadcast(action, message)

    async def broadcast(self, action, message):
        await self.channel_layer.group_send(self.room_group_name, {
            "type": "room.signal", "user": self.user.pk, "action": action,
            "source": self.channel_name, "message": message,
        })

    async def room_signal(self, event):
        if self.user.pk != event["user"]:
            await self.send(text_data=json.dumps({
                "action": event["action"], "source": event["source"], "message": event["message"]
            }))
