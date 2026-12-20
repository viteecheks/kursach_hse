from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path

from apps.catalog import views

urlpatterns = [
    path("", views.index, name="index"),
    path("compare/<int:pk>/", views.index, name="compare"),
    path("savings/", views.savings, name="savings"),
    path("savings/add/", views.add, name="add"),
    path("profile/", views.profile, name="profile"),
    path("inbox/", views.inbox, name="inbox"),
    path("inbox/<int:pk>/read/", views.mark_read, name="mark_read"),
    path("login/", auth.LoginView.as_view(template_name="catalog/login.html"), name="login"),
    path("logout/", auth.LogoutView.as_view(next_page="login"), name="logout"),
    path("admin/", admin.site.urls),
]
