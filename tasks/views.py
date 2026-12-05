from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from . import kpi as kpi_mod
from . import notify, perms, workflow
from .forms import (AttachmentForm, AvatarForm, BotSettingsForm, CommentForm, DecisionForm, PeriodForm, ProposalForm, TaskFilterForm,
                    TaskForm, TemplateForm)
from .models import (LANGUAGE_CHOICES, ChatMessage, ChatRoom, Notification, Profile, Proposal, ProposalStatus, Status, Task,
                     TaskEvent, TaskTemplate)

ACTION_LABELS = {
    "start": gettext_lazy("Ishni boshlash"),
    "submit": gettext_lazy("Tekshiruvga topshirish"),
    "accept": gettext_lazy("Qabul qilish"),
    "return": gettext_lazy("Qaytarish"),
    "cancel": gettext_lazy("Bekor qilish"),
}
EVENT_LABELS = {
    "create": gettext_lazy("vazifani yaratdi"),
    "edit": gettext_lazy("vazifani tahrirladi"),
    "reassign": gettext_lazy("ijrochini o'zgartirdi"),
    "start": gettext_lazy("ishni boshladi"),
    "submit": gettext_lazy("tekshiruvga topshirdi"),
    "accept": gettext_lazy("ishni qabul qildi"),
    "return": gettext_lazy("ishni qaytardi"),
    "cancel": gettext_lazy("vazifani bekor qildi"),
}


def _base_qs():
    return Task.objects.select_related("assignee__profile", "reviewer__profile", "creator__profile", "department")


# ---------- Vazifalar ----------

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


def _initial_from_template(request, user):
    initial = {"reviewer": user}
    managed = perms.managed_departments(user)
    if managed.count() == 1:
        initial["department"] = managed.first()
    tpl_id = request.GET.get("template")
    if tpl_id:
        tpl = TaskTemplate.objects.filter(pk=tpl_id, department__in=managed, is_active=True).first()
        if tpl:
            initial.update(department=tpl.department, title=tpl.title, description=tpl.description,
                           priority=tpl.priority,
                           deadline=timezone.localtime() + timedelta(hours=tpl.duration_hours))
    return initial


@login_required
def task_create(request):
    user = request.user
    if not perms.can_assign(user):
        messages.info(request, _("Vazifani faqat bo'lim rahbari beradi. Siz taklif yuborishingiz mumkin."))
        return redirect("proposal_create")

    proposal = None
    if request.GET.get("proposal") or request.POST.get("proposal"):
        proposal = get_object_or_404(Proposal, pk=request.GET.get("proposal") or request.POST.get("proposal"),
                                     status=ProposalStatus.PENDING)
        if not perms.can_decide_proposal(user, proposal):
            raise PermissionDenied

    if request.method == "POST":
        form = TaskForm(request.POST, user=user)
        if form.is_valid():
            with transaction.atomic():
                task = form.save(commit=False)
                task.creator = user
                task.save()
                workflow.created(user, task)
                if proposal:
                    proposal.status = ProposalStatus.APPROVED
                    proposal.task, proposal.decided_by, proposal.decided_at = task, user, timezone.now()
                    proposal.save()
                    transaction.on_commit(lambda: notify.proposal_decided(proposal))
            messages.success(request, _("Vazifa yaratildi va ijrochiga xabar yuborildi"))
            return redirect(task)
    else:
        initial = _initial_from_template(request, user)
        if proposal:
            initial.update(department=proposal.department, title=proposal.title,
                           description=proposal.description, priority=proposal.priority,
                           assignee=proposal.author)
        form = TaskForm(initial=initial, user=user)

    templates = TaskTemplate.objects.filter(department__in=perms.managed_departments(user), is_active=True)
    return render(request, "tasks/task_form.html", {
        "form": form, "title": _("Yangi vazifa"), "templates": templates, "proposal": proposal,
    })


@login_required
def task_edit(request, pk):
    task = get_object_or_404(Task, pk=pk)
    if not workflow.can_manage(request.user, task):
        raise PermissionDenied
    old_assignee, old_deadline = task.assignee, task.deadline
    form = TaskForm(request.POST or None, instance=task, user=request.user)
    if not request.user.is_staff and task.department_id:
        current = form.fields["department"].queryset
        form.fields["department"].queryset = type(task.department).objects.filter(
            Q(pk__in=current.values("pk")) | Q(pk=task.department_id))
    if request.method == "POST" and form.is_valid():
        task = form.save()
        if task.deadline != old_deadline:
            task.reminded_before_deadline = task.reminded_overdue = False
            task.save(update_fields=["reminded_before_deadline", "reminded_overdue"])
        if task.assignee_id != old_assignee.id:
            workflow.reassigned(request.user, task, old_assignee)
        else:
            TaskEvent.objects.create(task=task, actor=request.user, action="edit")
        messages.success(request, _("O'zgarishlar saqlandi"))
        return redirect(task)
    return render(request, "tasks/task_form.html", {"form": form, "title": _("Tahrirlash") + f": #{task.pk}", "task": task})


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
        messages.success(request, _("Bajarildi") + f": {ACTION_LABELS.get(action, action)}")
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
        notify.comment_added(c)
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
        messages.success(request, _("Fayl yuklandi"))
    else:
        messages.error(request, _("Faylni yuklab bo'lmadi"))
    return redirect(task)


# ---------- Takliflar ----------

@login_required
def proposal_list(request):
    user = request.user
    decide = Proposal.objects.select_related("author", "department")
    if not user.is_staff:
        decide = decide.filter(department__head=user)
    return render(request, "tasks/proposal_list.html", {
        "to_decide": decide.filter(status=ProposalStatus.PENDING) if perms.can_assign(user) else [],
        "decided": decide.exclude(status=ProposalStatus.PENDING)[:50] if perms.can_assign(user) else [],
        "mine": Proposal.objects.filter(author=user).select_related("department", "task")[:100],
    })


@login_required
def proposal_create(request):
    dept = perms.user_department(request.user)
    form = ProposalForm(request.POST or None, initial={"department": dept} if dept else None)
    if request.method == "POST" and form.is_valid():
        proposal = form.save(commit=False)
        proposal.author = request.user
        proposal.save()
        transaction.on_commit(lambda: notify.proposal_created(proposal))
        messages.success(request, _("Taklif bo'lim rahbariga yuborildi"))
        return redirect("proposal_list")
    return render(request, "tasks/proposal_form.html", {"form": form})


@login_required
def proposal_detail(request, pk):
    proposal = get_object_or_404(Proposal.objects.select_related("author", "department", "task"), pk=pk)
    can_decide = perms.can_decide_proposal(request.user, proposal)
    if not (can_decide or proposal.author_id == request.user.id):
        raise PermissionDenied
    return render(request, "tasks/proposal_detail.html", {
        "proposal": proposal, "can_decide": can_decide and proposal.status == ProposalStatus.PENDING,
        "decision_form": DecisionForm(),
    })


@login_required
@require_POST
def proposal_reject(request, pk):
    proposal = get_object_or_404(Proposal, pk=pk, status=ProposalStatus.PENDING)
    if not perms.can_decide_proposal(request.user, proposal):
        raise PermissionDenied
    form = DecisionForm(request.POST)
    form.is_valid()
    proposal.status = ProposalStatus.REJECTED
    proposal.decision_note = form.cleaned_data.get("note", "")
    proposal.decided_by, proposal.decided_at = request.user, timezone.now()
    proposal.save()
    notify.proposal_decided(proposal)
    messages.success(request, _("Taklif rad etildi"))
    return redirect("proposal_list")


# ---------- Shablonlar ----------

@login_required
def template_list(request):
    user = request.user
    qs = TaskTemplate.objects.select_related("department")
    managed = perms.managed_departments(user)
    if not user.is_staff:
        qs = qs.filter(department__in=managed)
    return render(request, "tasks/template_list.html", {
        "templates": qs, "can_manage": managed.exists(),
    })


@login_required
def template_edit(request, pk=None):
    user = request.user
    if not perms.can_assign(user):
        raise PermissionDenied
    tpl = None
    if pk:
        tpl = get_object_or_404(TaskTemplate, pk=pk, department__in=perms.managed_departments(user))
    form = TemplateForm(request.POST or None, instance=tpl, user=user)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not obj.created_by_id:
            obj.created_by = user
        obj.save()
        messages.success(request, _("Shablon saqlandi"))
        return redirect("template_list")
    return render(request, "tasks/template_form.html", {"form": form, "tpl": tpl})


# ---------- Chat ----------

def _msg_json(m):
    from .templatetags.taskco import avatar
    return {
        "id": m.id,
        "avatar": str(avatar(m.author, 30)),
        "author": m.author.get_full_name() or m.author.username,
        "author_id": m.author_id,
        "text": m.text,
        "time": timezone.localtime(m.created_at).strftime("%d.%m %H:%M"),
    }


@login_required
def chat(request, room_id=None):
    rooms = list(perms.chat_rooms_for(request.user))
    room = next((r for r in rooms if r.id == room_id), None) if room_id else (rooms[0] if rooms else None)
    if room is None:
        raise PermissionDenied
    msgs = list(room.messages.select_related("author__profile").order_by("-id")[:100])[::-1]
    return render(request, "tasks/chat.html", {"rooms": rooms, "room": room, "chat_messages": msgs})


@login_required
def chat_messages(request, room_id):
    room = get_object_or_404(ChatRoom, pk=room_id)
    if not perms.can_use_room(request.user, room):
        raise PermissionDenied
    if request.method == "POST":
        text = (request.POST.get("text") or "").strip()[:4000]
        if text:
            msg = ChatMessage.objects.create(room=room, author=request.user, text=text)
            notify.chat_message(msg)
    after = int(request.GET.get("after") or request.POST.get("after") or 0)
    qs = room.messages.select_related("author__profile").filter(id__gt=after).order_by("id")[:200]
    return JsonResponse({"messages": [_msg_json(m) for m in qs]})


# ---------- Hisobotlar ----------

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


# ---------- Profil va til ----------

@login_required
def profile(request):
    prof, _created = Profile.objects.get_or_create(user=request.user)
    form = BotSettingsForm(instance=prof)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "avatar":
            avatar_form = AvatarForm(request.POST, request.FILES)
            if avatar_form.is_valid():
                avatar_form.save(prof)
                messages.success(request, _("Rasm yangilandi"))
            else:
                for err in avatar_form.errors.get("avatar", []):
                    messages.error(request, err)
        elif action == "avatar_remove":
            if prof.avatar:
                prof.avatar.delete(save=True)
            messages.success(request, _("Rasm o'chirildi"))
        elif action == "unlink":
            prof.telegram_chat_id = None
            prof.save(update_fields=["telegram_chat_id"])
            messages.success(request, _("Telegram uzildi"))
        elif action == "link":
            prof.new_link_code()
        elif action == "test":
            if prof.telegram_chat_id and notify.send_test(prof):
                messages.success(request, _("Sinov xabari yuborildi. Telegram'ni tekshiring."))
            else:
                messages.error(request, _("Xabar yuborilmadi. Chat ID to'g'riligini va botga /start yozganingizni tekshiring."))
        else:
            form = BotSettingsForm(request.POST, instance=prof)
            if form.is_valid():
                prof = form.save()
                messages.success(request, _("Sozlamalar saqlandi"))
                resp = redirect("profile")
                resp.set_cookie(settings.LANGUAGE_COOKIE_NAME, prof.language, max_age=365 * 24 * 3600, samesite="Lax")
                return resp
            return render(request, "tasks/profile.html", _profile_ctx(prof, form))
        return redirect("profile")
    return render(request, "tasks/profile.html", _profile_ctx(prof, form))


def _profile_ctx(prof, form):
    link = None
    if prof.telegram_link_code and settings.TELEGRAM_BOT_USERNAME:
        link = f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={prof.telegram_link_code}"
    return {"profile": prof, "tg_link": link, "form": form,
            "bot_username": settings.TELEGRAM_BOT_USERNAME, "bot_configured": bool(settings.TELEGRAM_BOT_TOKEN)}


@login_required
def notifications(request):
    qs = Notification.objects.filter(user=request.user, show_in_app=True)
    if request.method == "POST":
        qs.filter(is_read=False).update(is_read=True)
        return redirect("notifications")
    return render(request, "tasks/notifications.html", {"items": qs[:200]})


@login_required
def notification_open(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    if not n.is_read:
        n.is_read = True
        n.save(update_fields=["is_read"])
    url = n.url if n.url and url_has_allowed_host_and_scheme(n.url, allowed_hosts={request.get_host()}) else "/"
    return redirect(url)


@require_POST
def set_language(request):
    lang = request.POST.get("language")
    nxt = request.POST.get("next") or "/"
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = "/"
    resp = HttpResponseRedirect(nxt)
    if lang in dict(LANGUAGE_CHOICES):
        resp.set_cookie(settings.LANGUAGE_COOKIE_NAME, lang, max_age=365 * 24 * 3600, samesite="Lax")
        if request.user.is_authenticated:
            Profile.objects.filter(user=request.user).update(language=lang)
    return resp
