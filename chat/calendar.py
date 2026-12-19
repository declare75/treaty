from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import CustomUser, Lesson, Message, Notice, Slot, Promo, Redemption
from . import billing

HOUR = timedelta(hours=1)


class SlotForm(forms.Form):
    repeat = forms.TypedChoiceField(label="Повторять еженедельно", coerce=int,required=False,
        choices=[(1,"Один раз"),(4,"4 недели"),(8,"8 недель"),(12,"12 недель")])
    trial = forms.BooleanField(label="Бесплатное пробное занятие",required=False)
    start = forms.DateTimeField(label="Начало по Москве", widget=forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "step": "900"}))
    topic = forms.CharField(label="Предмет или тема", max_length=100)
    price = forms.DecimalField(label="Цена за 60 минут, ₽", decimal_places=2, max_digits=10,
                               min_value=Decimal("1"))

    def clean_start(self):
        start = self.cleaned_data["start"]
        if start.minute % 15 or start.second or start.microsecond:
            raise forms.ValidationError("Выберите время с шагом в 15 минут.")
        if not timezone.now() < start < timezone.now() + timedelta(days=365):
            raise forms.ValidationError("Выберите будущее время в пределах года.")
        return start


def available_notices(user):
    now = timezone.now()
    return user.notices.filter(due__lte=now).filter(
        Q(reminder=False) | Q(lesson__status="scheduled", lesson__date_time__gt=now))


def notice_count(request):
    if not hasattr(request, "user") or not request.user.is_authenticated:
        return {}
    upcoming = request.user.notices.filter(reminder=True, due__gt=timezone.now(),
        lesson__status="scheduled").order_by("due").values_list("due",flat=True).first()
    return {"unread": available_notices(request.user).filter(read=False).count(), "upcoming": upcoming}


def inform(lesson, title):
    now = timezone.now()
    lesson.notices.filter(reminder=True).delete()
    events = []
    for uid in (lesson.teacher_id, lesson.student_id):
        events.append(Notice(user_id=uid, lesson=lesson, title=title, due=now))
        if lesson.status == "scheduled":
            for gap, label in [(24 * HOUR, "Занятие через сутки"), (HOUR / 4, "Занятие через 15 минут")]:
                due = lesson.date_time - gap
                if due > now:
                    events.append(Notice(user_id=uid, lesson=lesson, title=label, due=due, reminder=True))
    Notice.objects.bulk_create(events)


@login_required
def notices(request):
    items = available_notices(request.user)
    if request.method == "GET" and request.GET.get("summary"):
        summary = notice_count(request)
        next_time = summary["upcoming"]
        return JsonResponse({"count":summary["unread"], "next":int(next_time.timestamp()) if next_time else "",
                             "label":items.filter(read=False).order_by("-due").values_list("title",flat=True).first()})
    if request.method == "POST":
        items.filter(read=False).update(read=True)
        return redirect("notices")
    items = items.select_related("lesson__teacher", "lesson__student").order_by("-due", "-pk")
    page = Paginator(items, 15).get_page(request.GET.get("page"))
    for item in page:
        item.peer = item.lesson.student if item.lesson.teacher_id == request.user.pk else item.lesson.teacher
    from .push import public_key
    return render(request, "desktop/notices.html", {"items": page,"push_key":public_key()})


def lock_users(*ids):
    # All booking paths lock accounts in the same order. SQLite uses BEGIN IMMEDIATE.
    return {u.pk: u for u in CustomUser.objects.select_for_update().filter(pk__in=ids).order_by("pk")}


def busy(ids, start, duration, *, skip_lesson=None, skip_slot=None):
    end = start + duration
    lessons = Lesson.objects.filter(Q(teacher_id__in=ids) | Q(student_id__in=ids),
                                    status__in=["scheduled", "in_progress"],
                                    date_time__lt=end).exclude(pk=skip_lesson)
    if lessons.filter(date_time__gt=start - F("duration")).exists():
        return True
    return Slot.objects.filter(teacher_id__in=ids, lesson__isnull=True,
                               start__gt=start-HOUR, start__lt=end).exclude(pk=skip_slot).exists()


def week_url(day, teacher_id=None):
    url = reverse("availability", args=[teacher_id]) if teacher_id else reverse("calendar")
    return f"{url}?date={day.isoformat()}"


@login_required
def week(request, teacher_id=None):
    user = request.user
    teacher = get_object_or_404(CustomUser, pk=teacher_id, is_teacher=True, is_active=True) if teacher_id else None
    today = timezone.localdate()
    try:
        selected = date.fromisoformat(request.GET.get("date", today.isoformat()))
    except ValueError:
        selected = today
    if abs((selected - today).days) > 730:
        selected = today
    monday = selected - timedelta(days=selected.weekday())
    start = timezone.make_aware(datetime.combine(monday, time()))
    end = start + timedelta(days=7)
    days = {monday + timedelta(days=i): [] for i in range(7)}
    now = timezone.now()
    if not teacher:
        lessons = Lesson.objects.filter(Q(teacher=user) | Q(student=user), date_time__gte=start,
                                        date_time__lt=end).exclude(status="declined").select_related(
                                            "teacher", "student", "reservation","hold")
        for lesson in lessons:
            lesson.peer = lesson.teacher if user.pk == lesson.student_id else lesson.student
            lesson.can_cancel = (lesson.status == "scheduled" and lesson.date_time > now
                                 and (hasattr(lesson, "reservation") or hasattr(lesson,"hold")))
            days[timezone.localdate(lesson.date_time)].append({"at": lesson.date_time, "lesson": lesson})
    if teacher or user.is_teacher:
        packages = {(p.topic,p.price):p for p in user.packages.filter(teacher=teacher,remaining__gt=0)} if teacher else {}
        slots = Slot.objects.filter(teacher=teacher or user, lesson__isnull=True,
                                    start__gte=start, start__gt=now, start__lt=end)
        for slot in slots:
            slot.package = packages.get((slot.topic,slot.price))
            slot.deals = [(n,n*slot.price) for n in (4,8,12)]
            days[timezone.localdate(slot.start)].append({"at": slot.start, "slot": slot})
    for entries in days.values():
        entries.sort(key=lambda x: x["at"])
    moving = None
    if teacher and request.GET.get("move", "").isdigit() and len(request.GET["move"]) < 18:
        moving = get_object_or_404(Slot, pk=request.GET["move"], teacher=teacher,
                                   lesson__student=user, lesson__status="scheduled", start__gt=now)
    return render(request, "desktop/calendar.html", {
        "teacher": teacher, "days": days, "today": today, "monday": monday,
        "sunday": monday + timedelta(days=6), "moving": moving,
        "previous": week_url(monday - timedelta(days=7), teacher_id),
        "following": week_url(monday + timedelta(days=7), teacher_id),
        "current": week_url(today, teacher_id),
        "slot_form": SlotForm(initial={"start": datetime.combine(max(selected, today+timedelta(days=1)),time(15))}),
    })


@login_required
@require_POST
@transaction.atomic
def publish(request):
    if not request.user.is_teacher:
        raise Http404
    form = SlotForm(request.POST)
    if not form.is_valid():
        messages.error(request, next(iter(form.errors.values()))[0])
        return redirect("calendar")
    start = form.cleaned_data["start"]
    lock_users(request.user.pk)
    count = form.cleaned_data["repeat"] or 1
    dates = [start+timedelta(weeks=i) for i in range(count)]
    if any(busy([request.user.pk], day, HOUR) for day in dates):
        messages.error(request, "Одно из выбранных окон занято. Серия не опубликована.")
    else:
        Slot.objects.bulk_create([Slot(teacher=request.user,start=day,topic=form.cleaned_data["topic"],
            trial=form.cleaned_data["trial"], price=form.cleaned_data["price"]) for day in dates])
        messages.success(request, f"Опубликовано свободных часов: {count}.")
    return redirect(week_url(timezone.localdate(start)))


@login_required
@require_POST
@transaction.atomic
def remove(request, pk):
    lock_users(request.user.pk)
    slot = get_object_or_404(Slot.objects.select_for_update(), pk=pk, teacher=request.user, lesson=None)
    slot.delete()
    messages.success(request, "Свободное время снято с публикации.")
    return redirect(week_url(timezone.localdate(slot.start)))


@login_required
@require_POST
@transaction.atomic
def book(request, pk):
    teacher_id = get_object_or_404(Slot, pk=pk).teacher_id
    if teacher_id == request.user.pk:
        raise Http404
    accounts = lock_users(teacher_id, request.user.pk)
    teacher, student = accounts[teacher_id], accounts[request.user.pk]
    slot = get_object_or_404(Slot.objects.select_for_update(), pk=pk)
    back = week_url(timezone.localdate(slot.start), teacher_id)
    if not teacher.is_active or not teacher.is_teacher or slot.lesson_id or slot.start <= timezone.now():
        messages.error(request, "Это время больше недоступно.")
        return redirect(back)
    old = None
    if request.POST.get("move"):
        if not request.POST["move"].isdecimal() or len(request.POST["move"]) > 18:
            raise Http404
        old = get_object_or_404(Slot, pk=request.POST["move"], teacher=teacher, lesson__student=student,
                               lesson__status="scheduled", start__gt=timezone.now())
        if old.price != slot.price or old.topic != slot.topic or old.trial != slot.trial:
            messages.error(request, "Перенос возможен на занятие с той же темой и стоимостью.")
            return redirect(back)
    if busy(accounts.keys(), slot.start, HOUR, skip_lesson=old.lesson_id if old else None, skip_slot=pk):
        messages.error(request, "Время пересекается с другим занятием.")
        return redirect(back)
    if old:
        lesson = old.lesson
        old.lesson = None
        old.save(update_fields=["lesson"])
        lesson.date_time = slot.start
        lesson.save()
        title = "Занятие перенесено"
    else:
        if slot.trial and Lesson.objects.filter(student=student,teacher=teacher,price=0,
                reservation__trial=True).exclude(status="declined").exists():
            messages.error(request,"Пробное занятие доступно один раз у каждого преподавателя.")
            return redirect(back)
        count = int(request.POST.get("weeks","1")) if request.POST.get("weeks") in ("4","8","12") else 1
        if slot.trial:
            count = 1
        package = None
        if not slot.trial and request.POST.get("package"):
            package = student.packages.select_for_update().filter(teacher=teacher,topic=slot.topic,
                price=slot.price,remaining__gte=count).first()
            if not package:
                messages.error(request,"Недостаточно занятий в абонементе.")
                return redirect(back)
        price = Decimal(0) if slot.trial else slot.price
        code = request.POST.get("promo","").strip().upper()
        if code:
            promo = Promo.objects.select_for_update().filter(code=code,active=True,expires__gte=timezone.localdate()).first()
            if not promo or count!=1 or package or slot.trial or Redemption.objects.filter(student=student,promo=promo).exists():
                messages.error(request,"Промокод недоступен. Он действует один раз на одиночный платный урок.")
                return redirect(back)
            price = (price*(100-promo.percent)/100).quantize(Decimal("0.01"))
        dates = [slot.start+timedelta(weeks=i) for i in range(count)]
        series = list(Slot.objects.select_for_update().filter(teacher=teacher,topic=slot.topic,
            price=slot.price,start__in=dates,trial=slot.trial,lesson=None).order_by("start"))
        if len(series) != count or any(busy(accounts.keys(),s.start,HOUR,skip_slot=s.pk) for s in series[1:]):
            messages.error(request,"Не все недели свободны. Ничего не списано.")
            return redirect(back)
        if not package and student.balance < price*count:
            messages.error(request,"Недостаточно средств на балансе.")
            return redirect(back)
        title = "Пробное занятие" if slot.trial else "Занятие забронировано"
        for item in series:
            lesson = Lesson.objects.create(student=student, teacher=teacher, status="scheduled", topic=item.topic,
                                           price=price, date_time=item.start, duration=HOUR)
            if not billing.reserve(lesson,package):
                transaction.set_rollback(True)
                messages.error(request,"Не удалось зарезервировать оплату.")
                return redirect(back)
            if code:
                Redemption.objects.create(promo=promo,student=student,lesson=lesson,discount=slot.price-price)
            item.lesson = lesson
            item.save(update_fields=["lesson"])
            inform(lesson,title)
        Message.objects.create(sender=student,receiver=teacher,
            content=f"{title}: {slot.topic}, {timezone.localtime(slot.start):%d.%m в %H:%M} МСК. Всего: {count}.")
        messages.success(request,f"{title}. Всего: {count}.")
        return redirect(week_url(timezone.localdate(slot.start)))
    slot.lesson = lesson
    slot.save(update_fields=["lesson"])
    inform(lesson, title)
    Message.objects.create(sender=student, receiver=teacher,
        content=f"{title}: {slot.topic}, {timezone.localtime(slot.start):%d.%m в %H:%M} МСК.")
    messages.success(request, title)
    return redirect(week_url(timezone.localdate(slot.start)))


@login_required
@require_POST
@transaction.atomic
def cancel(request, pk):
    lesson = get_object_or_404(Lesson.objects.filter(Q(teacher=request.user) | Q(student=request.user)).filter(
        Q(reservation__isnull=False)|Q(hold__isnull=False)),pk=pk)
    accounts = lock_users(lesson.teacher_id, lesson.student_id)
    lesson = get_object_or_404(Lesson.objects.select_for_update(), pk=pk, status="scheduled",
                               date_time__gt=timezone.now())
    teacher, student = accounts[lesson.teacher_id], accounts[lesson.student_id]
    hold = billing.Hold.objects.select_for_update().filter(lesson=lesson).first()
    if hold:
        if not billing.refund(hold):
            raise Http404
    else:
        # Reservations made before the introduction of holds were credited immediately.
        credit = (lesson.price * Decimal("0.90")).quantize(Decimal("0.01"))
        if not CustomUser.objects.filter(pk=teacher.pk, balance__gte=credit).update(balance=F("balance")-credit):
            messages.error(request, "Не удалось выполнить возврат. Бронь сохранена.")
            return redirect("calendar")
        billing.move(student.pk,lesson.price,"refund",lesson)
    if hasattr(lesson,"reservation"):
        slot = lesson.reservation
        slot.lesson = None
        slot.save(update_fields=["lesson"])
        if request.user.pk == teacher.pk:
            slot.delete()
    lesson.status = "declined"
    lesson.save()
    inform(lesson, "Бронь отменена · выполнен возврат")
    text = "Занятие возвращено в абонемент." if hold and hold.package_id else f"Возврат: {lesson.price} ₽."
    Message.objects.create(sender=request.user, receiver=teacher if request.user == student else student,
                           content=f"Бронь отменена: {lesson.topic}. {text}")
    messages.success(request, "Бронь отменена. "+text)
    return redirect(week_url(timezone.localdate(lesson.date_time)))
