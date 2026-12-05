from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import kpi as kpi_mod
from . import workflow
from .forms import AttachmentForm, CommentForm, PeriodForm, TaskFilterForm, TaskForm
from .models import Profile, Status, Task, TaskEvent

ACTION_LABELS = {
    "start": "Ishni boshlash",
    "submit": "Tekshiruvga topshirish",
    "accept": "Qabul qilish",
    "return": "Qaytarish",
    "cancel": "Bekor qilish",
}
EVENT_LABELS = {
    "create": "vazifani yaratdi",
    "edit": "vazifani tahrirladi",
    "reassign": "ijrochini o'zgartirdi",
    "start": "ishni boshladi",
    "submit": "tekshiruvga topshirdi",
    "accept": "ishni qabul qildi",
    "return": "ishni qaytardi",
    "cancel": "vazifani bekor qildi",
}


def _base_qs():
    return Task.objects.select_related("assignee", "reviewer", "creator")


@login_required
def board(request):
    form = TaskFilterForm(request.GET or None)
    qs = form.apply(_base_qs(), request.user) if request.GET else _base_qs()
    recent = timezone.now() - timedelta(days=14)
    columns = []
    for status in (Status.NEW, Status.IN_PROGRESS, Status.REVIEW, Status.DONE):
        items = qs.filter(status=status)
        if status == Status.DONE:
            items = items.filter(completed_at__gte=recent).order_by("-completed_at")
        columns.append({"status": status, "label": status.label, "tasks": list(items[:100])})
    return render(request, "tasks/board.html", {"columns": columns, "filter_form": form})


@login_required
def task_list(request):
    form = TaskFilterForm(request.GET or None)
    qs = form.apply(_base_qs(), request.user) if request.GET else _base_qs()
    status = request.GET.get("status")
    if status in Status.values:
        qs = qs.filter(status=status)
    return render(request, "tasks/task_list.html", {
        "tasks": qs.order_by("-created_at")[:500], "filter_form": form,
        "statuses": Status.choices, "current_status": status,
    })


@login_required
def task_create(request):
    form = TaskForm(request.POST or None, initial={"reviewer": request.user})
    if request.method == "POST" and form.is_valid():
        task = form.save(commit=False)
        task.creator = request.user
        task.save()
        workflow.created(request.user, task)
        messages.success(request, "Vazifa yaratildi va ijrochiga xabar yuborildi")
        return redirect(task)
    return render(request, "tasks/task_form.html", {"form": form, "title": "Yangi vazifa"})


@login_required
def task_edit(request, pk):
    task = get_object_or_404(Task, pk=pk)
    if not workflow.can_manage(request.user, task):
        raise PermissionDenied
    old_assignee, old_deadline = task.assignee, task.deadline
    form = TaskForm(request.POST or None, instance=task)
    if request.method == "POST" and form.is_valid():
        task = form.save()
        if task.deadline != old_deadline:
            task.reminded_before_deadline = task.reminded_overdue = False
            task.save(update_fields=["reminded_before_deadline", "reminded_overdue"])
        if task.assignee_id != old_assignee.id:
            workflow.reassigned(request.user, task, old_assignee)
        else:
            TaskEvent.objects.create(task=task, actor=request.user, action="edit")
        messages.success(request, "O'zgarishlar saqlandi")
        return redirect(task)
    return render(request, "tasks/task_form.html", {"form": form, "title": f"Tahrirlash: #{task.pk}", "task": task})


@login_required
def task_detail(request, pk):
    task = get_object_or_404(_base_qs(), pk=pk)
    actions = [(a, ACTION_LABELS[a]) for a in workflow.available_actions(request.user, task)]
    events = [(e, EVENT_LABELS.get(e.action, e.action)) for e in task.events.select_related("actor")]
    return render(request, "tasks/task_detail.html", {
        "task": task,
        "actions": actions,
        "can_edit": workflow.can_manage(request.user, task),
        "comment_form": CommentForm(),
        "attachment_form": AttachmentForm(),
        "events": events,
        "comments": task.comments.select_related("author"),
    })


@login_required
@require_POST
def task_action(request, pk, action):
    task = get_object_or_404(Task, pk=pk)
    try:
        workflow.apply(request.user, task, action, request.POST.get("note", ""))
        messages.success(request, f"Bajarildi: {ACTION_LABELS.get(action, action)}")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect(task)


@login_required
@require_POST
def task_comment(request, pk):
    task = get_object_or_404(Task, pk=pk)
    form = CommentForm(request.POST)
    if form.is_valid():
        c = form.save(commit=False)
        c.task, c.author = task, request.user
        c.save()
    return redirect(task)


@login_required
@require_POST
def task_attach(request, pk):
    task = get_object_or_404(Task, pk=pk)
    form = AttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        a = form.save(commit=False)
        a.task, a.uploaded_by = task, request.user
        a.save()
        messages.success(request, "Fayl yuklandi")
    else:
        messages.error(request, "Faylni yuklab bo'lmadi")
    return redirect(task)


@login_required
def workload(request):
    return render(request, "tasks/workload.html", {"rows": kpi_mod.workload()})


@login_required
def kpi(request):
    today = date.today()
    initial = {"start": today.replace(day=1), "end": today}
    form = PeriodForm(request.GET or None, initial=initial)
    if request.GET and form.is_valid():
        start, end = form.cleaned_data["start"], form.cleaned_data["end"]
    else:
        start, end = initial["start"], initial["end"]
        form = PeriodForm(initial=initial)
    rows = kpi_mod.kpi(start, end)
    return render(request, "tasks/kpi.html", {"rows": rows, "form": form, "start": start, "end": end})


@login_required
def profile(request):
    prof, _ = Profile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        if request.POST.get("unlink"):
            prof.telegram_chat_id = None
            prof.save(update_fields=["telegram_chat_id"])
            messages.success(request, "Telegram uzildi")
        else:
            prof.new_link_code()
        return redirect("profile")
    from django.conf import settings
    link = None
    if prof.telegram_link_code and settings.TELEGRAM_BOT_USERNAME:
        link = f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={prof.telegram_link_code}"
    return render(request, "tasks/profile.html", {"profile": prof, "tg_link": link})
