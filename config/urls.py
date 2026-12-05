from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path

from tasks.views_media import protected_media

admin.site.site_header = "TaskCo boshqaruv paneli"
admin.site.site_title = "TaskCo"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    re_path(r"^media/(?P<path>.*)$", protected_media, name="media"),
    path("", include("tasks.urls")),
]
