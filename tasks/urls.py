from django.urls import path

from . import views

urlpatterns = [
    path("", views.board, name="board"),
    path("tasks/", views.task_list, name="task_list"),
    path("tasks/new/", views.task_create, name="task_create"),
    path("tasks/<int:pk>/", views.task_detail, name="task_detail"),
    path("tasks/<int:pk>/edit/", views.task_edit, name="task_edit"),
    path("tasks/<int:pk>/action/<str:action>/", views.task_action, name="task_action"),
    path("tasks/<int:pk>/comment/", views.task_comment, name="task_comment"),
    path("tasks/<int:pk>/attach/", views.task_attach, name="task_attach"),
    path("workload/", views.workload, name="workload"),
    path("kpi/", views.kpi, name="kpi"),
    path("profile/", views.profile, name="profile"),
]
