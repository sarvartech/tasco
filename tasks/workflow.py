"""Vazifa holatlari bo'yicha o'tishlar: kim nima qila oladi."""
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import notify
from .models import Status, TaskEvent
from .perms import can_manage_task as can_manage
from .perms import can_review_task


def available_actions(user, task):
    actions = []
    if task.status == Status.NEW and user.id == task.assignee_id:
        actions.append("start")
    if task.status in (Status.NEW, Status.IN_PROGRESS) and user.id == task.assignee_id:
        actions.append("submit")
    if task.status == Status.REVIEW and can_review_task(user, task):
        actions += ["accept", "return"]
    if task.is_open and can_manage(user, task):
        actions.append("cancel")
    return actions


def _log(task, user, action, note=""):
    TaskEvent.objects.create(task=task, actor=user, action=action, note=note)


@transaction.atomic
def apply(user, task, action, note=""):
    if action not in available_actions(user, task):
        raise PermissionDenied(_("Bu amalni bajarishga ruxsat yo'q"))
    now = timezone.now()
    if action == "start":
        task.status = Status.IN_PROGRESS
        task.started_at = task.started_at or now
    elif action == "submit":
        task.status = Status.REVIEW
        task.started_at = task.started_at or now
        task.submitted_at = now
    elif action == "accept":
        task.status = Status.DONE
        task.completed_at = now
    elif action == "return":
        if not note.strip():
            raise ValueError(_("Qaytarish sababini yozing"))
        task.status = Status.IN_PROGRESS
        task.submitted_at = None
        task.return_count += 1
    elif action == "cancel":
        task.status = Status.CANCELLED
    task.save()
    _log(task, user, action, note)

    callbacks = {
        "submit": lambda: notify.task_submitted(task),
        "accept": lambda: notify.task_accepted(task),
        "return": lambda: notify.task_returned(task, note),
    }
    if action in callbacks:
        transaction.on_commit(callbacks[action])
    return task


def created(user, task):
    _log(task, user, "create")
    transaction.on_commit(lambda: notify.task_assigned(task))


def reassigned(user, task, old_assignee):
    _log(task, user, "reassign", f"{old_assignee} → {task.assignee}")
    task.reminded_before_deadline = False
    task.reminded_overdue = False
    task.save(update_fields=["reminded_before_deadline", "reminded_overdue"])
    transaction.on_commit(lambda: notify.task_assigned(task))
