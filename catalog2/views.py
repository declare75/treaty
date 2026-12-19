from .models import Announcement, Subject, Review
from django.db.models import Prefetch, Q
from .forms import AnnouncementForm, ReviewForm
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from chat.models import Lesson
from django.contrib import messages
from django.core.paginator import Paginator
from django.views.decorators.cache import cache_page
from django.core.cache import cache


CustomUser = get_user_model()


def teacher_required(view_func):
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_teacher:
            return JsonResponse({'message': 'Только сотрудники могут выполнять это действие.'}, status=403)
        return view_func(request, *args, **kwargs)
    return _wrapped_view

def catalog2_home(request):
    if request.method == 'POST':
        if not request.user.is_authenticated or not request.user.is_teacher:
            return JsonResponse({'message': 'Требуется аккаунт преподавателя.'}, status=403)
        form = AnnouncementForm(request.POST, request.FILES)
        if form.is_valid():
            announcement = form.save(commit=False)
            announcement.is_approved = False
            announcement.user = request.user
            announcement.save()
            return JsonResponse({'message': 'Объявление успешно отправлено на модерацию!'})
        else:
            return JsonResponse({'message': 'Ошибка в отправленных данных.'}, status=400)

    if not request.user.is_authenticated and request.GET.get('action') == 'contact':
        messages.warning(request, 'Чтобы связаться, необходимо войти в аккаунт.')
        return redirect('catalog2_home')


    subjects_cache_key = 'all_subjects'
    subjects = cache.get(subjects_cache_key)
    if not subjects:
        subjects = Subject.objects.all()
        cache.set(subjects_cache_key, subjects, 60 * 60)


    catalog2 = Announcement.objects.filter(is_approved=True, user__is_active=True,
        user__is_teacher=True).select_related('user', 'subject').prefetch_related(
        Prefetch('user__reviews_received', queryset=Review.objects.filter(visible=True).select_related('reviewer').order_by('-pk'))
    ).order_by('pk')
    query = request.GET.get("q", "").strip()[:100]
    favorites = set(request.user.tutors.filter(favorite=True).values_list("teacher_id",flat=True)) if request.user.is_authenticated else set()
    if request.GET.get("favorites"):
        catalog2 = catalog2.filter(user_id__in=favorites)
    subject = request.GET.get("subject", "")
    if subject.isdecimal() and len(subject) < 10:
        catalog2 = catalog2.filter(subject_id=int(subject))
    if query:
        # SQLite's default case-insensitive comparison covers ASCII only.
        for word in query.split()[:5]:
            match = Q()
            for value in {word, word.lower(), word.capitalize(), word.upper()}:
                match |= (Q(user__first_name__icontains=value) | Q(user__last_name__icontains=value)
                          | Q(subject__name__icontains=value) | Q(description__icontains=value))
            catalog2 = catalog2.filter(match)
    if request.GET.get("sort") == "rating":
        catalog2 = catalog2.order_by("-user__rating", "pk")
    paginator = Paginator(catalog2, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    form = ReviewForm()

    return render(request, 'desktop/catalog.html', {
        'favorites': favorites,
        'query': query, 'subject_id': subject, 'sort': request.GET.get("sort"),
        'catalog2': page_obj,
        'form': form,
        'subjects': subjects,
    })

def success_page(request):
    return render(request, 'catalog2/success_page.html')

@login_required
@teacher_required
def add_announcement(request):
    if request.method == 'POST':
        form = AnnouncementForm(request.POST, request.FILES)
        if form.is_valid():
            announcement = form.save(commit=False)
            announcement.user = request.user
            announcement.save()
            return redirect('catalog2_home')
        else:
            return JsonResponse({'message': 'Ошибка в форме'}, status=400)

    form = AnnouncementForm()
    return render(request, 'desktop/announcement.html', {'form': form})

@login_required
def user_announcements(request):
    user_announcements = Announcement.objects.filter(user=request.user)
    return render(request, 'catalog2/posts.html', {'announcements': user_announcements})

@login_required
def edit_announcement(request):
    if request.method == 'POST':
        data = request.POST
        announcement_id = data.get('id')
        announcement = get_object_or_404(Announcement, id=announcement_id, user=request.user)

        form = AnnouncementForm(data, request.FILES, instance=announcement)
        if form.is_valid():
            announcement.is_approved = False
            form.save()
            return JsonResponse({'success': True, 'message': 'Объявление успешно обновлено!'})
        else:
            return JsonResponse({'success': False, 'message': 'Ошибка в форме'}, status=400)

    return JsonResponse({'success': False, 'message': 'Неверный метод запроса'}, status=405)

@cache_page(60 * 60)
def get_subjects(request):
    subjects = Subject.objects.all()
    subjects_data = [{"id": subject.id, "name": subject.name} for subject in subjects]
    return JsonResponse({"subjects": subjects_data})

@login_required
def add_review(request, teacher_id):
    teacher = get_object_or_404(CustomUser, id=teacher_id, is_teacher=True, is_active=True)


    if not Lesson.has_completed_lesson(student=request.user, teacher=teacher):
        messages.warning(request, 'Вы можете оставить отзыв только после завершенного занятия с этим преподавателем.')
        return redirect('catalog2_home')

    if request.method == "POST":
        form = ReviewForm(request.POST, instance=Review.objects.filter(
            reviewer=request.user, teacher=teacher).first())
        if form.is_valid():
            review = form.save(commit=False)
            review.reviewer = request.user
            review.teacher = teacher
            review.save()
            messages.success(request, "Отзыв сохранён.")
            return redirect("catalog2_home")
    else:
        form = ReviewForm(instance=Review.objects.filter(reviewer=request.user, teacher=teacher).first())

    return render(request, "desktop/review.html", {"form": form, "teacher": teacher})
