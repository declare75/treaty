from django.urls import path
from . import views,security,office,service
from django.contrib.auth import views as auth
from django.contrib.auth.views import LogoutView

urlpatterns = [
    path("office/",office.office,name="office_home"),
    path("office/export.xlsx",office.export,name="export"),
    path("office/document/<int:pk>/",office.document,name="document"),
    path("office/<str:section>/",office.office,name="office"),
    path("office/<str:section>/<int:pk>/",office.decide,name="decide"),
    path("support/",service.support,name="support"),
    path("support/<int:pk>/",service.support,name="ticket"),
    path("apply/",service.application,name="apply"),
    path("security/",security.settings_page,name="security"),
    path("verify/<str:key>/",security.verify,name="verify"),
    path("reset/",security.Reset.as_view(),name="password_reset"),
    path("reset/sent/",auth.PasswordResetDoneView.as_view(template_name="desktop/reset.html"),name="password_reset_done"),
    path("reset/<uidb64>/<token>/",auth.PasswordResetConfirmView.as_view(template_name="desktop/reset.html"),name="password_reset_confirm"),
    path("reset/complete/",auth.PasswordResetCompleteView.as_view(template_name="desktop/reset.html"),name="password_reset_complete"),
    path('health', views.health, name='health'),
    path('', views.index, name='home'),
    path('catalog', views.catalog, name='catalog'),
    path('profile', views.profile_view),
    path('help', views.help, name='help'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('register/', views.register_view, name='register'),
    path('profile/', views.profile_view, name='profile'),
    path('login/', views.login_view, name='login'),
    path('profile/recharge/', views.recharge_balance_view, name='recharge_balance'),
]
