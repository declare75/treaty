from django.urls import path
from . import views
from . import workbook

app_name = 'videocall'  # 🛠️ ADDED: Define app_name for namespace

urlpatterns = [
    path("work/<int:pk>/",workbook.workbook,name="work"),
    path("page/<int:pk>/",workbook.picture,name="picture"),
    path('', views.main_view, name='main'),
]
