from django.urls import path
from . import views
from . import calendar
from . import billing, study

urlpatterns = [
    path("message/<int:pk>/",views.manage_message,name="manage_message"),
    path("wallet/",billing.wallet,name="wallet"),
    path("wallet/provider/",billing.webhook,name="billing_webhook"),
    path("wallet/operation/<str:kind>/",billing.transact,name="transact"),
    path("wallet/dispute/<int:pk>/",billing.dispute,name="dispute"),
    path("wallet/buy/<int:pk>/<int:count>/",billing.buy,name="buy"),
    path("study/",study.dashboard,name="study"),
    path("favorite/<int:pk>/",study.favorite,name="favorite"),
    path("notes/<int:pk>/",study.notes,name="student_notes"),
    path("homework/<int:pk>/",study.homework,name="homework"),
    path("homework/<int:pk>/solution/",study.solution,name="homework_solution"),
    path("draft/",study.draft,name="draft"),
    path("notebook/<int:pk>/",study.notebook,name="notebook"),
    path("drawing/<int:pk>/",study.drawing,name="drawing"),
    path("calendar/", calendar.week, name="calendar"),
    path("calendar/teacher/<int:teacher_id>/", calendar.week, name="availability"),
    path("calendar/publish/", calendar.publish, name="publish_slot"),
    path("calendar/<int:pk>/remove/", calendar.remove, name="remove_slot"),
    path("calendar/<int:pk>/book/", calendar.book, name="book_slot"),
    path("calendar/<int:pk>/cancel/", calendar.cancel, name="cancel_slot"),
    path("notices/", calendar.notices, name="notices"),
    path('files/<int:pk>/<str:name>', views.attachment, name='attachment'),
    path('chats/', views.chat_list_view, name='chat_list_view'),
    path('chat/<int:receiver_id>/', views.chat_view, name='chat_view'),
    path('chat/<int:receiver_id>/send/', views.send_message, name='send_message'),
    path('chat/<int:receiver_id>/schedule/', views.schedule_lesson, name='schedule_lesson'),
    path('chat/<int:receiver_id>/confirm/<int:lesson_id>/', views.confirm_lesson, name='confirm_lesson'),
    path('chat/<int:receiver_id>/decline/<int:lesson_id>/', views.decline_lesson, name='decline_lesson'),
    path('chat/<int:receiver_id>/start/<int:lesson_id>/', views.start_lesson, name='start_lesson'),
    path('chat/<int:receiver_id>/end/<int:lesson_id>/', views.end_lesson, name='end_lesson'),
]
