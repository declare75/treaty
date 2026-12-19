from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include
from django.contrib import admin
from django.views.generic import RedirectView
from chat import push

# All sign-ins use the same second factor, including Django staff.
admin.site.login = lambda request,extra_context=None: RedirectView.as_view(url="/?login=1")(request)

urlpatterns = [
    path("worker.js",push.worker),
    path("subscribe/",push.subscribe),
    path('', include('main.urls')),
    path('catalog2/', include('catalog2.urls')),
    path('secret/admin/', admin.site.urls),
    path('chats/', include('chat.urls')),
    path('videocall/', include('videocall.urls', namespace='videocall')),
    path(
        'favicon.ico',
        RedirectView.as_view(url='/static/main/img/t.svg', permanent=True)),
]

if settings.DEBUG:
    for folder in ("avatars", "demo"):
        urlpatterns += static(settings.MEDIA_URL + folder + "/", document_root=settings.MEDIA_ROOT / folder)
