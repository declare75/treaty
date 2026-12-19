import json
import os
import re
from datetime import date, timedelta
from io import BytesIO

import requests
from PIL import Image, UnidentifiedImageError
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q, Avg, Count
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import aget_object_or_404, get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from asgiref.sync import sync_to_async

from .models import CustomUser, Enrollment, Lesson, Homework, Notebook, Notice


def mine(user):
    return Lesson.objects.filter(Q(student=user)|Q(teacher=user)).select_related("student","teacher")


@login_required
@never_cache
def dashboard(request):
    user = request.user
    lessons = mine(user)
    tasks = Homework.objects.filter(lesson__in=lessons).select_related(
        "lesson__teacher","lesson__student").order_by("-pk")
    students = CustomUser.objects.filter(lessons_as_student__teacher=user).annotate(
        lessons=Count("lessons_as_student", filter=Q(lessons_as_student__status="completed")))
    notes_map = dict(user.roster.values_list("student_id","notes"))
    for student in students:
        student.memo = notes_map.get(student.pk,"")
    stats = tasks.filter(lesson__student=user).aggregate(
        total=Count("id"),checked=Count("score"),average=Avg("score"))
    finished = lessons.filter(status="completed")
    return render(request,"desktop/study.html",{
        "students":students, "tasks":tasks, "stats":stats,
        "progress":finished.filter(student=user).values("teacher__first_name","teacher__last_name",
            "teacher_id").annotate(total=Count("pk")).order_by("-total"),
        "eligible":finished.filter(teacher=user).order_by("-date_time"),
        "books":lessons.filter(Q(notebook__isnull=False)|Q(pages__isnull=False)).distinct().order_by("-date_time"),
        "deadline":timezone.localdate()+timedelta(days=7),
        "ai":os.getenv("TREATY_LOCAL_AI") == "1",
    })


@login_required
@require_POST
def favorite(request,pk):
    teacher = get_object_or_404(CustomUser,is_teacher=True,pk=pk,is_active=True)
    item,_ = Enrollment.objects.get_or_create(teacher=teacher,student=request.user)
    item.favorite = request.POST.get("save") == "1"
    item.save(update_fields=["favorite"])
    return JsonResponse({"favorite":item.favorite})


@login_required
@require_POST
def notes(request,pk):
    if not Lesson.objects.filter(teacher=request.user,student_id=pk).exists():
        raise Http404
    Enrollment.objects.update_or_create(teacher=request.user,student_id=pk,
        defaults={"notes":request.POST.get("notes","")[:5000]})
    messages.success(request,"Личная заметка сохранена.")
    return redirect("study")


@login_required
@require_POST
@transaction.atomic
def homework(request,pk):
    data,user = request.POST, request.user
    if pk == 0:
        ref = data.get("lesson","")
        if not ref.isdecimal() or len(ref)>18:
            raise Http404
        lesson = get_object_or_404(Lesson,pk=ref,teacher=user,status="completed")
        try:
            due = date.fromisoformat(data.get("due",""))
        except ValueError:
            due = None
        assignment = data.get("assignment","").strip()
        solution = data.get("teacher_solution","").strip()
        if not due or due < timezone.localdate() or not 1 <= len(assignment) <= 8000 or len(solution)>8000:
            messages.error(request,"Проверьте срок, текст задания и решения.")
            return redirect("study")
        Homework.objects.create(lesson=lesson,due=due,assignment=assignment,teacher_solution=solution)
        recipient,title = lesson.student,"Новое домашнее задание"
    else:
        task = get_object_or_404(Homework.objects.select_for_update(),pk=pk,lesson__in=mine(user))
        lesson = task.lesson
        if user.pk == lesson.student_id and task.score is None and data.get("answer","").strip():
            task.answer = data["answer"].strip()[:8000]
            recipient,title = lesson.teacher,"Ответ на домашнее задание"
        elif user.pk == lesson.teacher_id and task.answer and data.get("score","") in [str(i) for i in range(101)]:
            task.score = int(data["score"])
            task.feedback = data.get("feedback","")[:4000]
            recipient,title = lesson.student,"Домашнее задание проверено"
        else:
            raise Http404
        task.save(update_fields=["answer","feedback","score"])
    Notice.objects.create(user=recipient,lesson=lesson,title=title,due=timezone.now())
    messages.success(request,"Сохранено. Уведомление отправлено.")
    return redirect("study")


@login_required
@never_cache
@require_POST
async def draft(request):
    user = await request.auser()
    if not user.is_teacher:
        raise Http404
    topic = request.POST.get("topic","").strip()[:400]
    if not topic:
        return JsonResponse({"error":"Введите тему и уровень ученика."},status=400)
    return await request_generation(user,topic)


@login_required
@never_cache
@require_POST
async def solution(request,pk):
    user = await request.auser()
    task = await aget_object_or_404(Homework.objects.only("assignment"),pk=pk,lesson__teacher=user)
    if request.POST.get("action") == "generate":
        return await request_generation(user,task.assignment,solve_only=True)
    key = request.POST.get("teacher_solution","").strip()
    if request.POST.get("action") != "save" or not 1 <= len(key) <= 8000:
        return JsonResponse({"error":"Введите решение до 8 000 символов."},status=400)
    await Homework.objects.filter(pk=task.pk,lesson__teacher=user).aupdate(teacher_solution=key)
    return JsonResponse({"saved":True})


async def request_generation(user,topic,solve_only=False):
    if os.getenv("TREATY_LOCAL_AI") != "1":
        return JsonResponse({"error":"Локальная модель не подключена."},status=503)
    lock = f"draft:{user.pk}"
    if not await cache.aadd(lock,1,200):
        return JsonResponse({"error":"ИИ ещё обрабатывает предыдущий запрос."},status=429)
    try:
        return await sync_to_async(generate,thread_sensitive=False)(topic,solve_only)
    finally:
        await cache.adelete(lock)


EXERCISE_SCHEMA = {
    "type": "object",
    "properties": {
        "exercises": {
            "type": "array", "minItems": 3, "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {field: {"type":"string"} for field in ("question","solution","answer")},
                "required": ["question","solution","answer"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["exercises"],
    "additionalProperties": False,
}


def split_exercises(content):
    exercises = json.loads(content)["exercises"]
    if not isinstance(exercises,list) or len(exercises) != 3:
        raise ValueError("Incomplete homework")
    questions, solutions = [], []
    for i, item in enumerate(exercises,1):
        question, solution, answer = (item[field].strip() for field in ("question","solution","answer"))
        if not all((question,solution,answer)) or re.search(r"\b(?:ответы?|решение)\s*:",question,re.I):
            raise ValueError("Invalid exercise")
        questions.append(f"{i}. {question}")
        solutions.append(f"{i}. {solution}\nОтвет: {answer}")
    text, key = "\n\n".join(questions), "\n\n".join(solutions)
    if max(len(text),len(key)) > 8000:
        raise ValueError("Homework too long")
    return {"text":text, "teacher_solution":key}


def generate(topic,solve_only=False):
    instructions = (
        "Ты методист. Составь на русском языке ровно три коротких упражнения по теме учителя, "
        "от простого к сложному. Учти класс. Каждое упражнение должно содержать все данные "
        "для решения. Верни JSON с массивом exercises. Для каждого упражнения заполни три поля: "
        "question — только условие для ученика, без подсказок, решений и ответов; "
        "solution — краткий ход решения для преподавателя с вычислениями или обоснованием; "
        "answer — итоговый ответ, для открытого вопроса — пример верного ответа. "
        "Проверь соответствие решения условию. Без нумерации, заголовков, Markdown и LaTeX."
    )
    if solve_only:
        instructions = (
            "Реши для преподавателя все упражнения из сообщения. Не придумывай и не меняй задания. "
            "Приведи по порядку краткий ход решения каждого с вычислениями или обоснованием, "
            "затем отдельную строку «Ответ: ...». Для открытых вопросов дай образец ответа. "
            "Сохрани нумерацию. Пиши по-русски, без Markdown, LaTeX и приветствия."
        )
    payload = {"model":"treaty-local", "messages":[
        {"role":"system","content":instructions}, {"role":"user","content":topic}],
        "max_tokens":1400,"temperature":0.25}
    if not solve_only:
        payload["response_format"] = {"type":"json_schema","json_schema":{
            "name":"homework","strict":True,"schema":EXERCISE_SCHEMA}}
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post("http://127.0.0.1:18088/v1/chat/completions",
                json=payload,timeout=(3,180),allow_redirects=False)
            response.raise_for_status()
            choice = response.json()["choices"][0]
            text = choice["message"]["content"].strip()
            if text and choice.get("finish_reason") != "length":
                if solve_only and len(text)<=8000:
                    return JsonResponse({"teacher_solution":text})
                return JsonResponse(split_exercises(text))
    except (requests.RequestException,KeyError,ValueError,TypeError,IndexError,AttributeError):
        pass
    return JsonResponse({"error":"Qwen3 не вернула готовый черновик. Повторите запрос позже."},status=502)


@login_required
def notebook(request,pk):
    lesson = get_object_or_404(mine(request.user),pk=pk,status__in=["in_progress","completed"])
    if request.method == "POST":
        if request.user.pk != lesson.teacher_id:
            raise Http404
        file = request.FILES.get("drawing")
        if file:
            try:
                image = Image.open(file)
                if file.size > 5000000 or image.size != (1600,900) or image.format != "PNG":
                    raise ValueError
                cleaned = BytesIO()
                image.convert("RGB").save(cleaned,format="PNG")
            except (UnidentifiedImageError,ValueError,OSError,Image.DecompressionBombError):
                return JsonResponse({"error":"Некорректное изображение"},status=400)
        with transaction.atomic():
            book,_ = Notebook.objects.select_for_update().get_or_create(lesson=lesson)
            if file:
                previous = book.drawing.name
                book.drawing.save("board.png", ContentFile(cleaned.getvalue()),save=False)
                if previous and previous != book.drawing.name:
                    transaction.on_commit(lambda: book.drawing.storage.delete(previous), robust=True)
            book.text = request.POST.get("text","")[:12000]
            book.save()
        return JsonResponse({"success":True})
    return render(request,"desktop/notebook.html",{"lesson":lesson,"pages":lesson.pages.defer("picture")})


@login_required
def drawing(request,pk):
    book = get_object_or_404(Notebook,lesson__in=mine(request.user),lesson_id=pk)
    if not book.drawing:
        raise Http404
    return FileResponse(book.drawing.open("rb"),content_type="image/png")
