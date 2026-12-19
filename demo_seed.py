"""Local data for an empty fresh database. Run via manage.py shell."""
from datetime import date, timedelta
from secrets import token_urlsafe
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont
from main.models import CustomUser
from catalog2.models import Announcement, Subject, Review
from chat.models import Lesson, Message

if not settings.DEBUG or settings.SETTINGS_MODULE != "treatyproj.fresh" or CustomUser.objects.exists():
    raise SystemExit("Expected an empty local demo database.")

teachers = [
    ("Анна Волкова Игоревна", "Математика", "Разбираем параметры и геометрию для ЕГЭ. На первом уроке составим план подготовки.", 1500),
    ("Дмитрий Орлов Петрович", "Информатика", "Python с нуля. Пишем небольшие программы и решаем задания ЕГЭ.", 1700),
    ("София Морозова Андреевна", "Английский язык", "Разговорная практика от A2 до B2. Учимся понимать речь на слух и уверенно отвечать.", 1400),
    ("Илья Миронов Олегович", "Физика", "Механика и электричество через эксперименты. Готовлю к олимпиадам.", 1800),
    ("Вера Белова Ильинична", "Русский язык", "Работаем над сочинением и пунктуацией. Даю письменную обратную связь.", 1200),
    ("Олег Титов Игоревич", "История", "Собираем ленту времени, читаем карты и исторические источники.", 1300),
    ("Мария Зорина Алексеевна", "Химия", "Уравнения реакций и расчётные задачи. Подготовка к поступлению в медицинский вуз.", 1600),
    ("Павел Соколов Олегович", "Биология", "Генетика и анатомия в схемах. Повторяем материал с помощью карточек.", 1450),
    ("Нина Крылова Игоревна", "Математика", "Подтянем алгебру за 7–9 класс и подготовимся к ОГЭ без спешки.", 1100),
    ("Роман Белов Павлович", "Английский язык", "Английский для работы: переговоры, переписка и собеседования.", 1900),
    ("Алиса Полякова Олеговна", "Информатика", "Делаем первые сайты на HTML и CSS, добавляем интерактивность на JavaScript.", 1350),
    ("Иван Новиков Игоревич", "Обществознание", "Экономика и право на практических примерах. Разбираем вторую часть ЕГЭ.", 1500),
]
reviews = [
    "На первом занятии разобрали мои ошибки, теперь понятно, с чего начинать.",
    "Понравилось, что после урока остались конспект и задания для повторения.",
    "Много практики и понятные объяснения. На следующем уроке хочу разобрать ещё пару задач.",
    "Темп немного быстрый, но на все вопросы получил подробные ответы.",
    "За час успели разобрать две темы и проверить домашнее задание.",
]
now = timezone.localtime()
people = []
logins = []


def person(name, alias=None, teacher=False, admin=False):
    i = len(people)
    first, last, middle = name.split()
    email = f"{alias or f'demo{i}'}@example.test"
    password = token_urlsafe(11) if alias else None
    image = Image.new("RGB", (240, 240), ["#3455be", "#11776e", "#8c459b", "#aa5041", "#394a72"][i % 5])
    draw = ImageDraw.Draw(image)
    draw.text((120, 115), first[0]+last[0], font=ImageFont.truetype("arialbd.ttf", 90), anchor="mm", fill="white")
    avatar = f"demo/user-{i}.png"
    image.save(settings.MEDIA_ROOT / avatar)
    user = CustomUser.objects.create_user(email=email, password=password, first_name=first, last_name=last,
        middle_name=middle, is_teacher=teacher, is_staff=admin, is_superuser=admin,
        birthday=date(1991 + i % 8 if teacher else 2002, 4, 12), avatar=avatar,
        balance=12500 if teacher else 8000)
    people.append(user)
    if alias:
        logins.append((email, password))
    return user


with transaction.atomic():
    (settings.MEDIA_ROOT / "demo").mkdir(exist_ok=True, parents=True)
    students = [person("Максим Громов Александрович", "student"), person("Елена Лебедева Игоревна", "student2"),
                person("Виктор Смирнов Петрович"), person("Дарья Фомина Олеговна"), person("Михаил Сергеев Андреевич")]
    for i, (name, subject, description, price) in enumerate(teachers):
        teacher = person(name, "teacher" if i == 0 else None, teacher=True)
        course, _ = Subject.objects.get_or_create(name=subject)
        Announcement.objects.create(user=teacher, subject=course, is_approved=True,
                                    description=f"{description} {price} ₽ / 60 мин.")
        if not i:
            Announcement.objects.create(user=teacher, subject=course, description="Подготовка к олимпиадам для 8 класса.")
        for j in range(3):
            student = students[(i+j) % len(students)]
            Lesson.objects.create(student=student, teacher=teacher, topic=f"{subject}: вводное занятие",
                duration=timedelta(hours=1), date_time=now-timedelta(days=10+j), price=price, status="completed")
            Review.objects.create(teacher=teacher, reviewer=student, text=reviews[(i+j)%5], rating=4 if (i+j)%5==3 else 5)
        teacher.calculate_rating()
        if i >= 3:
            continue
        for j, student in enumerate(students[:2]):
            topic = ["Квадратные уравнения", "Циклы в Python", "Разговор о путешествиях"][i]
            start = (now+timedelta(days=i+1)).replace(hour=16+j*2, minute=0, second=0, microsecond=0)
            pending = (i+j)%2 == 0
            Lesson.objects.create(student=student, teacher=teacher, topic=topic, date_time=start,
                duration=timedelta(hours=1), price=price, status="pending" if pending else "scheduled")
            for k, text in enumerate([f"Здравствуйте! Можно разобрать тему «{topic}»?",
                    f"Да, предлагаю {start:%d.%m в %H:%M} по Москве. Час стоит {price} ₽.",
                    "Мне подходит. Нужно что-нибудь подготовить?",
                    "Пришлите вопросы заранее, чтобы я включила их в план." if not i else "Достаточно прислать вопросы в чат.",
                    "Хорошо, спасибо!", "Отправила приглашение на занятие." if pending and not i else
                    ("Жду подтверждения занятия." if pending else "Время забронировано, до встречи!")]):
                sender, receiver = (teacher, student) if k%2 else (student, teacher)
                msg = Message.objects.create(sender=sender, receiver=receiver, content=text)
                Message.objects.filter(pk=msg.pk).update(timestamp=now-timedelta(minutes=60*i+12*j+6-k))
    person("Алексей Ларин Иванович", "admin", admin=True)
    import demo_calendar
    import demo_learning
for row in logins:
    print(*row)
