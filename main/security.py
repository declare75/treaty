import base64
import hashlib
import io
import time
from datetime import timedelta

import pyotp
import qrcode
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.decorators import login_required
from django.contrib.auth.signals import user_logged_in
from django.contrib.auth.views import PasswordResetView
from django.contrib.sessions.models import Session
from django.core import signing
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.dispatch import receiver
from django.http import Http404
from django.shortcuts import redirect,render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from .models import CustomUser,SignIn


@receiver(user_logged_in)
def track(sender,request,user,**kwargs):
    if request and request.session.session_key:
        SignIn.objects.create(user=user,session=request.session.session_key,
            ip=request.META.get("REMOTE_ADDR"),browser=request.META.get("HTTP_USER_AGENT","")[:240])


def revoke(user,keep=None,session=None):
    keys=set(user.signins.values_list("session",flat=True))
    for row in Session.objects.filter(expire_date__gt=timezone.now()).exclude(session_key=keep).iterator():
        if session and row.session_key!=session:
            continue
        if row.session_key not in keys and row.get_decoded().get("_auth_user_id")!=str(user.pk):
            continue
        key=row.session_key
        row.delete()
        transaction.on_commit(lambda k=key:async_to_sync(get_channel_layer().group_send)(
            "session."+k,{"type":"session.closed"}),robust=True)
    if not keep and not session:
        user.subscriptions.all().delete()
        cache.delete(f"online:{user.pk}")


def cipher():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(
        ("treaty-otp:"+settings.SECRET_KEY).encode()).digest()))


def consume(user,code):
    if not code.isascii() or not code.isdigit() or len(code)!=6:
        return False
    otp=pyotp.TOTP(cipher().decrypt(user.otp_secret.encode()).decode())
    step=int(time.time())//30
    return otp.verify(code,for_time=step*30) and CustomUser.objects.filter(
        pk=user.pk,otp_secret=user.otp_secret,otp_step__lt=step).update(otp_step=step)==1


def limited(key,seconds=60):
    return not cache.add(key,1,seconds)


class Reset(PasswordResetView):
    template_name="desktop/reset.html"
    email_template_name="desktop/reset_email.txt"
    subject_template_name="desktop/reset_subject.txt"

    def form_valid(self,form):
        if limited("reset:"+str(self.request.META.get("REMOTE_ADDR"))):
            return redirect("password_reset_done")
        return super().form_valid(form)


@login_required
@never_cache
def verify(request,key):
    try:
        info=signing.loads(key,salt="email-confirm",max_age=3600)
    except signing.BadSignature:
        info=None
    if info==[request.user.pk,request.user.email]:
        CustomUser.objects.filter(pk=request.user.pk,email=info[1]).update(email_confirmed=True)
        messages.success(request,"Почта подтверждена.")
    else:
        messages.error(request,"Ссылка устарела или относится к другому аккаунту.")
    return redirect("security")


@login_required
@never_cache
def settings_page(request):
    user=request.user
    current=request.session.session_key
    if request.method=="POST":
        action=request.POST.get("action")
        if action=="mail":
            if not limited(f"verify:{user.pk}"):
                key=signing.dumps([user.pk,user.email],salt="email-confirm")
                url=request.build_absolute_uri(reverse("verify",args=[key]))
                send_mail("Подтверждение почты Treaty","Откройте ссылку в этом браузере в течение часа:\n"+url,
                          settings.DEFAULT_FROM_EMAIL,[user.email])
                messages.success(request,"Письмо для подтверждения подготовлено.")
            else:
                messages.error(request,"Следующее письмо можно запросить через минуту.")
        elif action=="others":
            revoke(user,current)
            messages.success(request,"Другие сеансы завершены.")
        elif action=="close":
            ref=request.POST.get("id","")
            row=user.signins.filter(pk=ref).first() if ref.isdecimal() and len(ref)<19 else None
            if not row or row.session==current:
                raise Http404
            revoke(user,current,row.session)
        elif action in ("enable","disable","setup"):
            if limited(f"otp:{user.pk}",2) or not user.check_password(request.POST.get("password","")):
                messages.error(request,"Проверьте пароль и повторите через пару секунд.")
            elif action=="setup" and not user.otp_secret:
                request.session["otp_setup"]=pyotp.random_base32()
            elif action=="enable" and not user.otp_secret and request.session.get("otp_setup"):
                secret=request.session["otp_setup"]
                if pyotp.TOTP(secret).verify(request.POST.get("code","")):
                    CustomUser.objects.filter(pk=user.pk,otp_secret="").update(
                        otp_secret=cipher().encrypt(secret.encode()).decode(),otp_step=int(time.time())//30)
                    del request.session["otp_setup"]
                    revoke(user,current)
                    messages.success(request,"Двухфакторная защита включена.")
                else:
                    messages.error(request,"Неверный код.")
            elif action=="disable" and user.otp_secret and consume(user,request.POST.get("code","")):
                CustomUser.objects.filter(pk=user.pk).update(otp_secret="",otp_step=-1)
                messages.success(request,"Двухфакторная защита отключена.")
            else:
                messages.error(request,"Проверьте код.")
        else:
            raise Http404
        return redirect("security")
    secret=request.session.get("otp_setup") if not user.otp_secret else None
    qr=None
    if secret:
        image=io.BytesIO()
        qrcode.make(pyotp.TOTP(secret).provisioning_uri(user.email,issuer_name="Treaty")).save(image,format="PNG")
        qr=base64.b64encode(image.getvalue()).decode()
    history=list(user.signins.order_by("-pk")[:50])
    alive=set(Session.objects.filter(session_key__in=[r.session for r in history],
        expire_date__gt=timezone.now()).values_list("session_key",flat=True))
    for row in history:
        row.live=row.session in alive
        row.current=row.session==current
    return render(request,"desktop/security.html",{"history":history,"qr":qr,"secret":secret,
        "local_mail":settings.EMAIL_BACKEND.endswith("filebased.EmailBackend")})
