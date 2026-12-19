import os
from channels.routing import ProtocolTypeRouter, URLRouter
from django.core.asgi import get_asgi_application
from channels.auth import AuthMiddlewareStack
from channels.security.websocket import AllowedHostsOriginValidator
from django.urls import path

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'treatyproj.settings')
http = get_asgi_application()

from chat.realtime import ChatConsumer, ActivityConsumer
from main.service import SupportSocket
from videocall.routing import websocket_urlpatterns

application = ProtocolTypeRouter({
    "http": http,
    "websocket": AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter([
        path("ws/chat/<int:peer>/", ChatConsumer.as_asgi()),
        path("ws/activity/", ActivityConsumer.as_asgi()),
        path("ws/ticket/<int:pk>/", SupportSocket.as_asgi()),
        *websocket_urlpatterns,
    ])))
})
