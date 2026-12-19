import base64
import json
import os
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, JsonResponse
from django.views.decorators.http import require_POST

from .models import BrowserPush


def public_key():
    if not os.getenv("VAPID_PRIVATE_KEY"):
        return ""
    from py_vapid import Vapid
    from cryptography.hazmat.primitives import serialization
    key = Vapid.from_file(os.environ["VAPID_PRIVATE_KEY"]).public_key
    raw = key.public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def worker(request):
    return FileResponse(open(settings.BASE_DIR/"main/static/main/desktop/worker.js","rb"),
                        content_type="application/javascript")


@login_required
@require_POST
def subscribe(request):
    try:
        body = json.loads(request.body)
        endpoint = body["endpoint"]
        url = urlsplit(endpoint)
        allowed = url.hostname in ("fcm.googleapis.com","updates.push.services.mozilla.com",
            "web.push.apple.com","wns.windows.com") or (url.hostname or "").endswith(".notify.windows.com")
        if (not allowed or url.scheme != "https" or url.netloc != url.hostname or len(endpoint)>2048
                or not re.fullmatch(r"[a-z0-9.-]+",url.netloc) or not url.path.startswith("/")):
            raise ValueError
        if body.get("remove"):
            request.user.subscriptions.filter(endpoint=endpoint).delete()
        else:
            keys = {k:body["keys"][k] for k in ("auth","p256dh")}
            if not all(isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_-]+={0,2}",v)
                       and len(v)<=128 for v in keys.values()):
                raise ValueError
            from cryptography.hazmat.primitives.asymmetric import ec
            public = base64.urlsafe_b64decode(keys["p256dh"]+"==")
            if len(base64.urlsafe_b64decode(keys["auth"]+"=="))!=16 or len(public)!=65:
                raise ValueError
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),public)
            BrowserPush.objects.update_or_create(endpoint=endpoint,defaults={"user":request.user,"keys":keys})
    except (ValueError,TypeError,KeyError,AttributeError):
        return JsonResponse({"success":False},status=400)
    return JsonResponse({"success":True})


def deliver(user_id,title,path):
    from pywebpush import webpush,WebPushException
    import requests
    delivered = True
    for sub in BrowserPush.objects.filter(user_id=user_id):
        try:
            webpush(subscription_info={"endpoint":sub.endpoint,"keys":sub.keys},
                    data=json.dumps({"title":title,"path":path}),timeout=8,ttl=900,
                    vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
                    vapid_claims={"sub":os.environ["VAPID_CONTACT"]})
        except WebPushException as exc:
            if exc.response is not None and exc.response.status_code in (404,410):
                sub.delete()
            else:
                delivered = False
        except (ValueError,requests.RequestException):
            delivered = False
    return delivered
