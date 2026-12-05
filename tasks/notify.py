"""Xodimlarga Telegram orqali bildirishnoma yuborish (har kimga o'z tilida)."""
from html import escape

from django.conf import settings
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext as _

from . import telegram
from .models import Profile


def _profile(user):
    if user is None:
        return None
    return Profile.objects.filter(user=user).only("telegram_chat_id", "language").first()


def _name(user):
    return escape(user.get_full_name() or user.username)


def _task_line(task):
    url = f"{settings.SITE_URL}{task.get_absolute_url()}"
    deadline = task.deadline.astimezone().strftime("%d.%m.%Y %H:%M")
    return (
        f'<a href="{url}"><b>#{task.pk} {escape(task.title)}</b></a>\n'
        f"{_('Muhimlik')}: {task.get_priority_display()}\n"
        f"{_('Muddat')}: {deadline}"
    )


def _send(user, build):
    """build() matnni qabul qiluvchining tilida yig'adi."""
    prof = _profile(user)
    if not prof or not prof.telegram_chat_id:
        return
    with translation.override(prof.language or settings.LANGUAGE_CODE):
        text = build()
    telegram.send_message(prof.telegram_chat_id, text)


def _task_msg(header_fn, task, extra_fn=None):
    def build():
        text = f"{header_fn()}\n\n{_task_line(task)}"
        extra = extra_fn() if extra_fn else ""
        if extra:
            text += f"\n\n{escape(extra)}"
        return text
    return build


def task_assigned(task):
    _send(task.assignee, _task_msg(
        lambda: "📌 " + _("Sizga yangi vazifa berildi (%(name)s)") % {"name": _name(task.creator)},
        task, lambda: task.description[:500]))


def task_submitted(task):
    _send(task.reviewer, _task_msg(
        lambda: "🔎 " + _("%(name)s ishni tekshiruvga topshirdi") % {"name": _name(task.assignee)}, task))


def task_accepted(task):
    _send(task.assignee, _task_msg(
        lambda: "✅ " + _("Ishingiz qabul qilindi (%(name)s)") % {"name": _name(task.reviewer)}, task))
    if task.creator_id not in (task.reviewer_id, task.assignee_id):
        _send(task.creator, _task_msg(lambda: "✅ " + _("Siz bergan vazifa bajarildi"), task))


def task_returned(task, reason):
    _send(task.assignee, _task_msg(
        lambda: "↩️ " + _("Ish qayta ishlashga qaytarildi (%(name)s)") % {"name": _name(task.reviewer)},
        task, lambda: f"{_('Sabab')}: {reason}"))


def deadline_soon(task):
    _send(task.assignee, _task_msg(lambda: "⏰ " + _("Vazifa muddatiga 24 soatdan kam vaqt qoldi"), task))


def overdue(task):
    _send(task.assignee, _task_msg(lambda: "🔴 " + _("Vazifa muddati o'tib ketdi"), task))
    if task.creator_id != task.assignee_id:
        _send(task.creator, _task_msg(
            lambda: "🔴 " + _("%(name)s vazifasi muddati o'tdi") % {"name": _name(task.assignee)}, task))


def _proposal_link(proposal):
    return f'{settings.SITE_URL}{reverse("proposal_detail", args=[proposal.pk])}'


def proposal_created(proposal):
    head = proposal.department.head
    if not head:
        return
    _send(head, lambda: (
        "💡 " + _("%(name)s yangi taklif berdi") % {"name": _name(proposal.author)}
        + f'\n\n<a href="{_proposal_link(proposal)}"><b>{escape(proposal.title)}</b></a>'
    ))


def proposal_decided(proposal):
    def build():
        if proposal.status == "approved":
            head = "✅ " + _("Taklifingiz vazifaga aylantirildi")
        else:
            head = "❌ " + _("Taklifingiz rad etildi")
        text = f'{head}\n\n<a href="{_proposal_link(proposal)}"><b>{escape(proposal.title)}</b></a>'
        if proposal.decision_note:
            text += f"\n\n{escape(proposal.decision_note)}"
        return text
    _send(proposal.author, build)
