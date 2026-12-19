# Treaty · занятия с репетитором

**[Локальный запуск](START-RU.md)** · **[Работа с ветками](CONTRIBUTING.md)** · **[Релиз develop → master](https://github.com/declare75/treaty/compare/master...develop)**

Рабочая ветка — `develop`. Релизы собираются в `master`. Для следующих изменений сначала открывайте PR в `develop`.

## Возможности
- Регистрация и авторизация пользователей.
- Поиск преподавателей по фильтрам.
- Планирование и назначение занятий.
- Редактирование профиля пользователя.
- Чат по WebSocket, голосовые сообщения, приватные вложения и уведомления.
- Видеоуроки, совместная доска, PDF, практика и конспекты.
- Домашние задания, прогресс и локальная Qwen3 с решениями для преподавателя.
- Бронирования, резервы, абонементы, промокоды и споры об оплате.
- Кабинет команды, модерация, поддержка, управление сеансами и TOTP.

## Архитектура
Приложение построено на трехуровневой архитектуре:
- **База данных**: SQLite3 для хранения данных пользователей, занятий и сообщений.
- **Бизнес-логика**: Реализована на Python с использованием:
  - **Django**: Обработка HTTP-запросов.
  - **Django Channels**: Асинхронный чат и поддержка видеозвонков.
  - **WebRTC**: Потоковая передача видео в реальном времени.
- **Интерфейс**: Разработан с использованием HTML, CSS и JavaScript.

Для повышения производительности реализованы индексы, а для безопасности — проверки прав доступа.

## Технологии
- **Backend**: Python, Django, Django Channels, WebRTC.
- **Frontend**: HTML, CSS, JavaScript.
- **Database**: SQLite3.


## Установка и запуск
Windows, Python 3.12, PowerShell:

```powershell
git clone -b develop https://github.com/declare75/treaty.git
cd treaty
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\start-local.ps1
```

Откройте http://127.0.0.1:8000/. Скрипт создаёт локальную базу `fresh.sqlite3`.
Для существующего сервера сначала проверьте историю миграций на резервной копии. Настройки `treatyproj.fresh` предназначены для новой базы. Данные пользователей, ключи и веса ИИ не входят в сборку. Реальные платежи в локальном режиме отключены.

## Ограничения использования
Коммерческое использование проекта или присвоение его авторства запрещено. Такие действия могут нарушать права интеллектуальной собственности и подлежат ответственности в соответствии со Статьей 146 Уголовного кодекса Российской Федерации (Нарушение авторских и смежных прав).

## Контакты
Если у вас есть вопросы или предложения, свяжитесь со мной: egmaxim343@gmail.com.

# Treaty · Tutor Web Application

"Tutor" is a modern web application designed for finding tutors, scheduling online lessons, and communicating via chat. The service provides a user-friendly interface, high performance, and security in line with industry standards.

## Features
- User registration and authentication.
- Tutor search with filters.
- Lesson scheduling and management.
- Profile editing.
- Asynchronous chat for communication.
- Real-time video conferencing.
- Lesson reserves, configurable commission, discounts and disputes.
- Shared boards, PDF pages, homework and a local Qwen3 teaching assistant.

## Architecture
The application is built on a three-tier architecture:
- **Database**: SQLite3 for storing user data, lessons, and messages.
- **Business Logic**: Implemented in Python using:
  - **Django**: Handling HTTP requests.
  - **Django Channels**: Asynchronous chat and video call support.
  - **WebRTC**: Real-time video streaming.
- **Interface**: Developed using HTML, CSS, and JavaScript.

Indexes are implemented for performance optimization, and access control checks ensure security.

## Technologies
- **Backend**: Python, Django, Django Channels, WebRTC.
- **Frontend**: HTML, CSS, JavaScript.
- **Database**: SQLite3.

## Installation and Setup
Use the Windows commands above or see [START-RU.md](START-RU.md). Python 3.12 is recommended.
Use `treatyproj.fresh` only for a new database. Check existing migrations against a backup before upgrading a server.
Develop on `develop`, then release via a pull request from `develop` to `master`.

## Usage Restrictions
Commercial use of the project or claiming its authorship is prohibited. Such actions may violate intellectual property rights and are subject to liability under Article 146 of the Criminal Code of the Russian Federation (Violation of Copyright and Related Rights).

## Contact
For questions or suggestions, feel free to reach out: egmaxim343@gmail.com.
