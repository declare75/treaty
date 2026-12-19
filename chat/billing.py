"""Balance operations, lesson reserves and verified YooKassa transactions."""
import logging
import os
import re
import uuid
from datetime import timedelta
from decimal import Decimal

import requests
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import CustomUser, Hold, Operation, Package, Slot, Notice, Lesson, Terms, Redemption

log = logging.getLogger(__name__)


def move(user_id, amount, kind, lesson=None):
    accounts = CustomUser.objects.filter(pk=user_id)
    if amount < 0:
        accounts = accounts.filter(balance__gte=-amount)
    if not accounts.update(balance=F("balance")+amount):
        return False
    Operation.objects.create(user_id=user_id, amount=amount, kind=kind, lesson=lesson)
    return True


def commission():
    return Terms.objects.filter(pk=1).values_list("commission",flat=True).first() if Terms.objects.filter(pk=1).exists() else 10


def reserve(lesson, package=None):
    if package:
        if not Package.objects.filter(pk=package.pk, remaining__gt=0, student=lesson.student,
                                      teacher=lesson.teacher, topic=lesson.topic, price=lesson.price).update(
                                          remaining=F("remaining")-1):
            return False
    elif not move(lesson.student_id, -lesson.price, "reserve", lesson):
        return False
    Hold.objects.create(lesson=lesson, amount=lesson.price, package=package,commission=commission())
    return True


def refund(hold):
    if hold.status not in ("held","disputed"):
        return False
    if hold.package_id:
        Package.objects.filter(pk=hold.package_id).update(remaining=F("remaining")+1)
    else:
        move(hold.lesson.student_id, hold.amount, "refund", hold.lesson)
    hold.status = "returned"
    Redemption.objects.filter(lesson=hold.lesson).delete()
    hold.save(update_fields=["status"])
    return True


def completed(lesson):
    Hold.objects.filter(lesson=lesson,status="held").update(release_at=timezone.now()+timedelta(hours=24))


@transaction.atomic
def refund_missed(pk):
    from .calendar import inform
    lesson = Lesson.objects.select_for_update().filter(pk=pk,status="scheduled").first()
    if not lesson or lesson.date_time + lesson.duration > timezone.now():
        return False
    hold = Hold.objects.select_for_update().filter(lesson=lesson,status="held").first()
    if not hold or not refund(hold):
        return False
    lesson.status = "declined"
    lesson.save()
    inform(lesson,"Урок не начался · выполнен возврат")
    return True


@transaction.atomic
def settle(pk, decision=None):
    hold = Hold.objects.select_for_update().get(pk=pk)
    if hold.lesson.status != "completed":
        return False
    if decision:
        if hold.status != "disputed":
            return False
        if decision == "refund":
            return refund(hold)
    elif hold.status != "held" or not hold.release_at or hold.release_at > timezone.now():
        return False
    amount = (hold.amount*(100-hold.commission)/100).quantize(Decimal("0.01"))
    move(hold.lesson.teacher_id, amount, "earning", hold.lesson)
    hold.status = "released"
    hold.save(update_fields=["status"])
    return True


@login_required
@require_POST
@transaction.atomic
def dispute(request, pk):
    hold = get_object_or_404(Hold.objects.select_for_update(), pk=pk, lesson__student=request.user,
                             lesson__status="completed", status="held", release_at__gt=timezone.now())
    reason = request.POST.get("reason","").strip()[:2000]
    if reason:
        hold.status = "disputed"
        hold.dispute = reason
        hold.save()
        Notice.objects.create(user=hold.lesson.teacher,lesson=hold.lesson,title="Открыт спор",due=timezone.now())
        messages.success(request,"Выплата приостановлена до рассмотрения спора.")
    return redirect("wallet")


@login_required
@require_POST
@transaction.atomic
def buy(request, pk, count):
    if count not in (4,8,12):
        raise Http404
    student = CustomUser.objects.select_for_update().get(pk=request.user.pk)
    slot = get_object_or_404(Slot.objects.exclude(teacher=student), pk=pk, trial=False, start__gt=timezone.now(),
                             teacher__is_active=True,teacher__is_teacher=True)
    if student.packages.filter(teacher=slot.teacher, topic=slot.topic, price=slot.price, remaining__gt=0).exists():
        messages.error(request,"У вас уже есть действующий абонемент.")
    elif move(student.pk, -slot.price*count, "bundle"):
        Package.objects.create(student=student,teacher=slot.teacher,topic=slot.topic,price=slot.price,
                               quantity=count,remaining=count)
        messages.success(request,"Абонемент куплен. Выберите время и оплату абонементом.")
    else:
        messages.error(request,"Недостаточно средств.")
    return redirect("wallet")


def provider_keys(payout):
    live = os.getenv("YOO_LIVE") == "1"
    if live and (settings.DEBUG or settings.SETTINGS_MODULE=="treatyproj.fresh"):
        return None,None
    prefix = "YOO_PAYOUT_" if payout else "YOO_SHOP_"
    key = os.getenv(prefix+"KEY","")
    if not key.startswith("live_" if live else "test_"):
        return None,None
    return os.getenv(prefix+"ID"),key


def available(user):
    total = Operation.objects.filter(user=user,kind__in=["earning","withdraw"]).exclude(
        status="canceled").aggregate(amount=Sum("amount"))["amount"] or Decimal(0)
    return max(Decimal(0),min(total,user.balance))


def demo():
    return settings.DEBUG and settings.SETTINGS_MODULE=="treatyproj.fresh" and os.getenv("YOO_LIVE")!="1"


def destination(user):
    return os.getenv(f"YOO_METHOD_{user.pk}")


def provider(op, create=False):
    payout = op.kind == "withdraw"
    keys = provider_keys(payout)
    if not all(keys):
        raise ValueError("provider is not configured")
    endpoint = "https://api.yookassa.ru/v3/" + ("payouts" if payout else "payments")
    payload = {"amount":{"value":f"{abs(op.amount):.2f}", "currency":"RUB"},
               "description":f"Treaty · операция {op.pk}", "metadata":{"operation":str(op.key)}}
    if create:
        if payout:
            payload["payment_method_id"] = destination(op.user)
        else:
            payload.update(capture=True,confirmation={"type":"redirect",
                "return_url":os.environ["TREATY_PUBLIC_URL"].rstrip("/") + reverse("wallet")})
        response = requests.post(endpoint,auth=keys,json=payload,timeout=10,
                                 headers={"Idempotence-Key":str(op.key)},allow_redirects=False)
    else:
        response = requests.get(endpoint+"/"+op.external,auth=keys,timeout=10,allow_redirects=False)
    response.raise_for_status()
    return response.json()


@transaction.atomic
def reconcile(pk, result):
    op = Operation.objects.select_for_update().get(pk=pk)
    if op.status != "pending":
        return
    if (op.kind not in ("payment","withdraw") or not isinstance(result,dict)
        or not isinstance(result.get("metadata"),dict)
        or result["metadata"].get("operation") != str(op.key)
        or result.get("amount") != {"currency":"RUB","value":f"{abs(op.amount):.2f}"}
        or result.get("test") is not (os.getenv("YOO_LIVE") != "1")
        or not isinstance(result.get("id"),str)
        or not re.fullmatch(r"[a-zA-Z0-9-]{1,128}", result["id"])
        or (op.external and op.external != result["id"])):
        raise ValueError("Payment mismatch")
    op.external = result["id"]
    if result["status"] == "succeeded":
        if op.kind == "payment":
            if result.get("paid") is not True:
                raise ValueError("Payment not captured")
            CustomUser.objects.filter(pk=op.user_id).update(balance=F("balance")+op.amount)
        op.status = "done"
    elif result["status"] == "canceled":
        if op.kind == "withdraw":
            CustomUser.objects.filter(pk=op.user_id).update(balance=F("balance")-op.amount)
        op.status = "canceled"
    op.save(update_fields=["status","external"])


class MoneyForm(forms.Form):
    amount = forms.DecimalField(max_digits=9, decimal_places=2,min_value=Decimal(1),max_value=Decimal(100000))
    key = forms.UUIDField()


@login_required
@require_POST
def transact(request, kind):
    form = MoneyForm(request.POST)
    payout = kind == "withdraw"
    simulated = payout and demo() and not all(provider_keys(True))
    if kind not in ("payment","withdraw") or not form.is_valid() or not (simulated or all(provider_keys(payout))):
        raise Http404
    amount, key = form.cleaned_data["amount"],form.cleaned_data["key"]
    with transaction.atomic():
        user = CustomUser.objects.select_for_update().get(pk=request.user.pk)
        if Operation.objects.filter(key=key).exists():
            return redirect("wallet")
        if payout:
            if not user.is_teacher or (not simulated and not destination(user)) or available(user) < amount:
                messages.error(request,"Проверьте доступную сумму и реквизиты.")
                return redirect("wallet")
            CustomUser.objects.filter(pk=user.pk).update(balance=F("balance")-amount)
        elif not os.getenv("TREATY_PUBLIC_URL"):
            raise Http404
        op = Operation.objects.create(key=key,kind=kind,user=user,amount=-amount if payout else amount,status="pending")
        if simulated:
            op.status="done"
            op.external="demo-"+str(key)
            op.save(update_fields=["external","status"])
            messages.success(request,"Учебный вывод проведён. Реального перевода нет.")
            return redirect("wallet")
    try:
        result = provider(op,True)
        reconcile(op.pk,result)
        url = result.get("confirmation",{}).get("confirmation_url")
        if not payout and url and url.startswith("https://"):
            return redirect(url)
    except (requests.RequestException,ValueError,KeyError):
        log.warning("Provider confirmation required for operation %s",op.pk)
        messages.warning(request,"Статус уточняется. Не повторяйте операцию, обратитесь в поддержку.")
    return redirect("wallet")


@csrf_exempt
@require_POST
def webhook(request):
    import json
    try:
        obj = json.loads(request.body)["object"]
        op = Operation.objects.get(key=uuid.UUID(obj["metadata"]["operation"]),kind__in=["payment","withdraw"])
        if not re.fullmatch(r"[a-zA-Z0-9-]{1,128}",obj["id"]) or op.external not in (None,obj["id"]):
            return HttpResponse(status=400)
        op.external = obj["id"]
        reconcile(op.pk,provider(op))
    except (ValueError,KeyError,TypeError,AttributeError,Operation.DoesNotExist):
        return HttpResponse(status=400)
    except requests.RequestException:
        return HttpResponse(status=503)
    return HttpResponse("ok")


@login_required
def wallet(request):
    user = request.user
    holds = Hold.objects.filter(Q(lesson__student=user)|Q(lesson__teacher=user)).select_related("lesson")
    earnings = user.operations.filter(kind="earning",status="done")
    month = timezone.localtime().replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    return render(request,"desktop/wallet.html", {
        "holds":holds.order_by("-pk"), "operations":user.operations.order_by("-pk")[:100],
        "packages":user.packages.select_related("teacher").order_by("-pk"),
        "total":earnings.aggregate(s=Sum("amount"))["s"] or 0,
        "commission":commission(),
        "month":earnings.filter(created__gte=month).aggregate(s=Sum("amount"))["s"] or 0,
        "withdrawable":available(user), "now":timezone.now(),
        "pay":all(provider_keys(False)) and os.getenv("TREATY_PUBLIC_URL"),
        "withdraw":all(provider_keys(True)) and bool(destination(user)),
        "demo_withdraw":demo() and not all(provider_keys(True)),
        "pay_key":uuid.uuid4(),"withdraw_key":uuid.uuid4(),
    })
