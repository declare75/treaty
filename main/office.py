"""Role-scoped operations for the Treaty team."""
import re
from datetime import timedelta,datetime,time
from decimal import Decimal
from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q,Sum
from django.http import FileResponse,Http404,HttpResponse
from django.shortcuts import get_object_or_404,redirect,render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django import forms
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from catalog2.models import Announcement,Review
from chat.models import (Audit,TeacherRequest,Lesson,Operation,Hold,Promo,Terms,Ticket,Notice)
from chat.billing import settle,commission
from .models import CustomUser
from .security import revoke

MENU = {
    "overview": ("Обзор","school",{"admin"}),
    "users": ("Пользователи","users",{"admin"}),
    "moderation": ("Модерация","check",{"moderator","admin"}),
    "support": ("Поддержка","message-circle",{"support","admin"}),
    "disputes": ("Споры","circle-help",{"admin","support"}),
    "money": ("Финансы","wallet",{"admin"}),
    "promos": ("Промокоды","star",{"admin"}),
    "audit": ("Журнал действий","clock-3",set()),
}


def allowed(user,section):
    return section in MENU and (user.is_superuser or user.role in MENU[section][2])


def access(user,section):
    if not allowed(user,section):
        raise Http404


def record(actor,action,target=None,detail="",warning=False):
    Audit.objects.create(actor=actor,target=target,action=action,detail=detail,warning=warning)


def page(request,items):
    return Paginator(items,25).get_page(request.GET.get("page"))


def period(request):
    days = {"1":1,"7":7,"30":30,"365":365}.get(request.GET.get("days"),30)
    today=timezone.localdate()
    start=timezone.make_aware(datetime.combine(today-timedelta(days=days-1),time.min))
    return days,start


def stats(request):
    days,start=period(request)
    now=timezone.now()
    lessons=Lesson.objects.filter(status="completed",date_time__range=(start,now))
    slots=24 if days==1 else min(days,30)
    counts=[0]*slots
    for at in lessons.values_list("date_time",flat=True):
        counts[min(slots-1,int((at-start).total_seconds()*slots/(days*86400)))]+=1
    peak=max(max(counts),1)
    chart=[{"height":round(100*n/peak),"n":n,"at":start+timedelta(days=days*i/slots)}
           for i,n in enumerate(counts)]
    incomes=Operation.objects.filter(kind="earning",status="done",created__range=(start,now)).select_related("lesson")
    fees=sum((row.lesson.price-row.amount for row in incomes if row.lesson_id),Decimal(0))
    users=CustomUser.objects.filter(is_active=True)
    online=cache.get_many([f"online:{pk}" for pk in users.values_list("pk",flat=True)])
    return {"days":days,"start":start,"end":now,"chart":chart,"users_total":CustomUser.objects.count(),
            "teachers":users.filter(is_teacher=True).count(),"students":users.filter(is_teacher=False).count(),
            "online":users.filter(pk__in=[key.split(":")[1] for key in online]),"count":sum(counts),
            "sales":lessons.aggregate(s=Sum("price"))["s"] or 0,"fees":fees,
            "new_accounts":users.filter(date_joined__gte=start).count(),
            "payments":Operation.objects.filter(created__range=(start,now)).select_related("user").order_by("-pk")}


@login_required
@never_cache
def office(request,section=None):
    user=request.user
    menu=[(key,label,icon) for key,(label,icon,_) in MENU.items() if allowed(user,key)]
    if not menu:
        raise Http404
    if not section:
        return redirect("office",menu[0][0])
    access(user,section)
    data={"section":section,"menu":menu,"title":MENU[section][0],"manager":allowed(user,"money")}
    if section in ("overview","money"):
        data.update(stats(request))
        data.update(commission=commission(),transactions=page(request,data["payments"]),
                    disputed=Hold.objects.filter(status="disputed").count(),
                    waiting=TeacherRequest.objects.filter(status="pending").count(),
                    support=Ticket.objects.filter(closed=False).count())
    elif section=="users":
        q=request.GET.get("q","").strip()[:100]
        users=CustomUser.objects.order_by("-pk")
        if q:
            for term in q.split()[:5]:
                match=Q(email__icontains=term)
                for word in (term,term.lower(),term.capitalize()):
                    match|=Q(first_name__icontains=word)|Q(last_name__icontains=word)
                if term.isdecimal() and len(term)<19:
                    match|=Q(pk=term)
                users=users.filter(match)
        data.update(rows=page(request,users),q=q,roles=CustomUser._meta.get_field("role").choices)
        ref=request.GET.get("user","")
        if ref.isdecimal() and len(ref)<19:
            person=get_object_or_404(CustomUser,pk=ref)
            data.update(person=person,history=page(request,Lesson.objects.filter(
                Q(student=person)|Q(teacher=person)).order_by("-date_time")),
                operations=page(request,person.operations.order_by("-pk")))
    elif section=="moderation":
        tab=request.GET.get("tab","applications")
        items={"applications":TeacherRequest.objects.select_related("user").order_by("status","-pk"),
               "ads":Announcement.objects.select_related("user","subject").order_by("is_approved","-pk"),
               "reviews":Review.objects.select_related("teacher","reviewer").order_by("-pk")}
        if tab not in items:
            raise Http404
        data.update(tab=tab,rows=page(request,items[tab]))
    elif section=="support":
        data["rows"]=page(request,Ticket.objects.select_related("author","target").order_by("closed","-updated"))
    elif section=="disputes":
        data["rows"]=page(request,Hold.objects.exclude(dispute="").select_related(
            "lesson__teacher","lesson__student").order_by("status","-pk"))
    elif section=="promos":
        data.update(rows=page(request,Promo.objects.order_by("-pk")),today=timezone.localdate())
    elif section=="audit":
        data["rows"]=page(request,Audit.objects.select_related("actor","target").order_by("-pk"))
    return render(request,"desktop/office.html",data)


class CouponForm(forms.ModelForm):
    percent=forms.IntegerField(min_value=1,max_value=99)

    class Meta:
        model=Promo
        fields=["code","percent","expires"]

    def clean_code(self):
        code=self.cleaned_data["code"].upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,32}",code):
            raise forms.ValidationError("Код: от 3 до 32 латинских букв, цифр, - или _.")
        return code

    def clean_expires(self):
        until=self.cleaned_data["expires"]
        if until<timezone.localdate():
            raise forms.ValidationError("Выберите дату не раньше сегодняшней.")
        return until


@login_required
@require_POST
@transaction.atomic
def decide(request,section,pk):
    actor=request.user
    access(actor,section)
    action=request.POST.get("action")
    reason=request.POST.get("reason","").strip()[:1500]
    target=None
    tab=""
    warning=False
    if section=="users":
        target=get_object_or_404(CustomUser.objects.select_for_update(),pk=pk)
        if actor==target or target.is_superuser or target.is_staff or (target.role and not actor.is_superuser):
            raise Http404
        if action=="role" and actor.is_superuser:
            role=request.POST.get("role","")
            if role not in dict(CustomUser._meta.get_field("role").choices):
                raise Http404
            target.role=role
            label="Роль: "+target.get_role_display()
            revoke(target)
        elif action=="unblock":
            target.is_active=True
            target.blocked_until=None
            label="Разблокировка"
        elif action in ("ban","warn") and reason:
            if action=="ban":
                days=request.POST.get("days")
                if days not in ("0","1","7","30"):
                    raise Http404
                target.is_active=False
                target.blocked_until=timezone.now()+timedelta(days=int(days)) if days!="0" else None
                revoke(target)
                label="Блокировка "+(days+" дн." if days!="0" else "бессрочно")
            else:
                warning=True
                label="Предупреждение"
        else:
            raise Http404
        target.save(update_fields=["role","is_active","blocked_until"])
    elif section=="moderation":
        tab=request.POST.get("tab")
        if action not in ("approve","reject"):
            raise Http404
        ok=action=="approve"
        if tab=="applications":
            item=get_object_or_404(TeacherRequest.objects.select_for_update(),pk=pk,status="pending")
            if not ok and not reason:
                messages.error(request,"Укажите причину отказа.")
                return redirect("office",section)
            target=item.user
            item.status="approved" if ok else "rejected"
            item.reason=reason
            item.save()
            if ok:
                CustomUser.objects.filter(pk=target.pk).update(is_teacher=True,verified=True)
            label="Заявка"
        elif tab=="ads":
            ad=get_object_or_404(Announcement.objects.select_for_update(),pk=pk)
            target=ad.user
            ad.is_approved=ok
            ad.save(update_fields=["is_approved"])
            label="Объявление"
        elif tab=="reviews":
            review=get_object_or_404(Review.objects.select_for_update(),pk=pk)
            target=review.reviewer
            if review.teacher_id==actor.pk:
                raise Http404
            review.visible=ok
            review.save(update_fields=["visible"])
            review.teacher.calculate_rating()
            label="Отзыв"
        else:
            raise Http404
        if target==actor:
            raise Http404
        label+=f" №{pk}: "+("одобрено" if ok else "отклонено")
    elif section=="disputes" and action in ("refund","release"):
        access(actor,"money")
        hold=get_object_or_404(Hold.objects.select_for_update(),pk=pk)
        lesson=hold.lesson
        if actor.pk in (lesson.teacher_id,lesson.student_id) or not reason or not settle(pk,action):
            raise Http404
        label="Спор №%s: "%pk+("возврат" if action=="refund" else "выплата")
        for participant in (lesson.student,lesson.teacher):
            Notice.objects.create(user=participant,lesson=lesson,title=label,due=timezone.now())
    elif section=="money" and action=="fee":
        rate=request.POST.get("rate","")
        if not rate.isdecimal() or len(rate)>2 or int(rate)>50:
            raise Http404
        Terms.objects.update_or_create(pk=1,defaults={"commission":int(rate)})
        label=f"Комиссия новых броней: {rate}%"
    elif section=="promos":
        if action=="new":
            form=CouponForm(request.POST)
            if not form.is_valid():
                messages.error(request,next(iter(form.errors.values()))[0])
                return redirect("office",section)
            item=form.save()
        elif action=="toggle":
            item=get_object_or_404(Promo.objects.select_for_update(),pk=pk)
            item.active=not item.active
            item.save()
        else:
            raise Http404
        label=f"Промокод {item.code} · {item.percent}% · "+("включён" if item.active else "отключён")
    else:
        raise Http404
    record(actor,label,target,reason,warning)
    messages.success(request,label)
    result=redirect("office",section)
    if tab:
        result["Location"]+="?tab="+tab
    if section=="users":
        result["Location"]+=f"?user={pk}"
    return result


@login_required
@never_cache
def export(request):
    access(request.user,"money")
    info=stats(request)
    book=Workbook()
    sheet=book.active
    sheet.title="Операции"
    sheet.append(["№","Дата (МСК)","Пользователь №","Урок №","Операция","Статус","Сумма, ₽","ID шлюза"])
    for op in info["payments"].iterator():
        sheet.append([op.pk,timezone.localtime(op.created).replace(tzinfo=None),op.user_id,op.lesson_id,
                      op.get_kind_display(),op.get_status_display(),op.amount,op.external])
    sheet.freeze_panes="A2"
    sheet.auto_filter.ref=sheet.dimensions
    for col,w in zip("ABCDEFGH",(10,24,21,14,23,20,19,46)):
        sheet.column_dimensions[col].width=w
    for row in sheet:
        for cell in row:
            cell.font=Font(name="Arial",size=11,bold=cell.row==1,color="FFFFFF" if cell.row==1 else "172344")
            if cell.row==1:
                cell.fill=PatternFill("solid",fgColor="385AE4")
            elif cell.column==7:
                cell.number_format='#,##0.00;[Red](#,##0.00);"-"'
            elif cell.column==8 and cell.value:
                cell.data_type="s"
    file=BytesIO()
    book.save(file)
    file.seek(0)
    record(request.user,f"Выгрузка операций за {info['days']} дн.")
    return FileResponse(file,as_attachment=True,filename=f"Treaty-{info['days']}d.xlsx")


@login_required
@never_cache
def document(request,pk):
    access(request.user,"moderation")
    item=get_object_or_404(TeacherRequest,pk=pk)
    record(request.user,"Просмотр документа",item.user)
    return FileResponse(item.document.open("rb"),as_attachment=True)
