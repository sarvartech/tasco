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
    path("proposals/", views.proposal_list, name="proposal_list"),
    path("proposals/new/", views.proposal_create, name="proposal_create"),
    path("proposals/<int:pk>/", views.proposal_detail, name="proposal_detail"),
    path("proposals/<int:pk>/reject/", views.proposal_reject, name="proposal_reject"),
    path("templates/", views.template_list, name="template_list"),
    path("templates/new/", views.template_edit, name="template_create"),
    path("templates/<int:pk>/", views.template_edit, name="template_edit"),
    path("chat/", views.chat, name="chat"),
    path("chat/<int:room_id>/", views.chat, name="chat_room"),
    path("chat/<int:room_id>/messages/", views.chat_messages, name="chat_messages"),
    path("workload/", views.workload, name="workload"),
    path("kpi/", views.kpi, name="kpi"),
    path("profile/", views.profile, name="profile"),
    path("notifications/", views.notifications, name="notifications"),
    path("notifications/<int:pk>/", views.notification_open, name="notification_open"),
    path("language/", views.set_language, name="set_language"),
]
