from django.contrib.auth import get_user_model
from django.http import JsonResponse
import json
from .forms import CustomUserForm
from django.views.decorators.http import require_POST
from django.contrib.auth.password_validation import validate_password
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.db.models import Q, Count
from catalog2.models import Subject
from catalog2.forms import AnnouncementForm
from chat.models import Lesson
from django.db import IntegrityError
from django.contrib.auth import authenticate, login
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import CustomUser
from . import security


CustomUser = get_user_model()


def health(request):
    return JsonResponse({"status": "ok"})


def index(request):
    subjects = Subject.objects.annotate(total=Count("announcement", filter=Q(
        announcement__is_approved=True, announcement__user__is_teacher=True,
        announcement__user__is_active=True))).filter(total__gt=0).order_by("-total", "pk")
    return render(request, 'desktop/home.html', {"subjects": subjects})


def catalog(request):
    return redirect("catalog2_home")


def profile(request):
    return render(request, 'main/profile.html')


def help(request):
    return render(request, 'desktop/help.html')


def profile_view(request):
    if not request.user.is_authenticated:
        messages.warning(
            request,
            'Чтобы увидеть данную страницу, необходимо авторизоваться.',
        )
        return redirect('home')

    if request.method == 'POST':
        user_form = CustomUserForm(request.POST, request.FILES, instance=request.user)

        if user_form.is_valid():
            user_form.save(commit=False).save(update_fields=list(user_form.changed_data))

            messages.success(request, 'Данные профиля успешно обновлены!')
            return redirect('profile')
    else:
        user_form = CustomUserForm(instance=request.user)

    user = request.user
    lessons = Lesson.objects.filter(Q(teacher=user) | Q(student=user)).select_related("student", "teacher")
    totals = lessons.aggregate(
        finished=Count("pk", filter=Q(status="completed")),
        booked=Count("pk", filter=Q(status__in=["scheduled", "in_progress"])),
        pending=Count("pk", filter=Q(status="pending")),
    )
    tab = request.GET.get("tab", "next")
    if tab == "history":
        rows = lessons.filter(status__in=["completed", "declined"]).order_by("-date_time")
    elif tab == "pending":
        rows = lessons.filter(status="pending").order_by("date_time")
    else:
        tab = "next"
        rows = lessons.filter(status__in=["scheduled", "in_progress"]).order_by("date_time")
    from django.core.paginator import Paginator
    page = Paginator(rows, 8).get_page(request.GET.get("page"))
    for row in page:
        row.peer = row.student if row.teacher_id == user.pk else row.teacher
    return render(request, "desktop/account.html", {
        "user_form": user_form, "totals": totals, "tab": tab, "lessons": page,
        "warnings":user.decisions_received.filter(warning=True).order_by("-pk")[:3],
        "post_form": AnnouncementForm() if user.is_teacher else None,
        "posts": user.prepods.select_related("subject").order_by("-pk") if user.is_teacher else [],
    })


def auth_data(request):
    key = f"auth:{request.path}:{request.META.get('REMOTE_ADDR')}"
    if not cache.add(key, 1, 60) and cache.incr(key) > 30:
        raise ValidationError("Подождите минуту и попробуйте снова.")
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        raise ValidationError("Некорректный запрос.")
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValidationError("Проверьте поля формы.")
    data["email"] = data.get("email", "").strip()
    validate_email(data["email"])
    if not 1 <= len(data.get("password", "")) <= 256:
        raise ValidationError("Проверьте пароль.")
    return data


@require_POST
def register_view(request):
    if request.method == 'POST':
        try:
            data = auth_data(request)

            last_name = data.get('last_name', '').strip()
            first_name = data.get('first_name', '').strip()
            middle_name = data.get('middle_name', '').strip()
            email = data.get('email')
            password = data.get('password')

            if max(map(len, (last_name, first_name, middle_name))) > 150:
                raise ValidationError("Максимум 150 символов в каждом поле имени.")
            if CustomUser.objects.filter(email__iexact=email).exists():
                return JsonResponse(
                    {
                        'success': False,
                        'message': 'Пользователь с таким email уже существует.',
                    }
                )

            if not all([last_name, first_name, middle_name, email, password]):
                return JsonResponse(
                    {
                        'success': False,
                        'message': 'Все поля обязательны для заполнения.',
                    }
                )

            validate_password(password, CustomUser(email=email, first_name=first_name, last_name=last_name))
            user = CustomUser.objects.create_user(
                email=email,
                password=password,
                last_name=last_name,
                first_name=first_name,
                middle_name=middle_name,
                username=email,
            )

            login(request, user)

            return JsonResponse(
                {
                    'success': True,
                    'message': 'Регистрация прошла успешно!',
                    'redirect_url': '/profile/',
                }
            )

        except ValidationError as exc:
            return JsonResponse({'success': False, 'message': exc.messages[0]}, status=400)
        except IntegrityError:
            return JsonResponse(
                {'success': False, 'message': 'Не удалось создать аккаунт.'}, status=409
            )

    return JsonResponse({'success': False, 'message': 'Некорректный запрос.'})


@require_POST
def login_view(request):
    if request.method == 'POST':
        try:
            data = auth_data(request)
        except ValidationError as exc:
            return JsonResponse({'success': False, 'message': exc.messages[0]}, status=400)
        email = data.get('email')
        password = data.get('password')

        user = authenticate(request, username=email, password=password)
        if user is not None:
            if user.otp_secret and not security.consume(user,data.get("otp","")):
                return JsonResponse({"success":False,"otp":True,"message":"Введите действующий код из приложения."})
            login(request, user)
            return JsonResponse({'success': True})
        else:
            return JsonResponse(
                {'success': False, 'message': 'Неверные учетные данные'}
            )

@login_required
def recharge_balance_view(request):
    messages.info(request, "Пополнение отключено до подключения платёжной системы.")
    return redirect('profile')
