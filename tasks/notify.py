"""Bildirishnomalar: saytdagi qo'ng'iroqcha + Telegram (xodim tanlagan turlar, o'z tilida).

Telegram xabarlari darhol yuborilmaydi: Notification jadvaliga "pending" bo'lib yoziladi va bot
jarayoni (runbot) ularni bir necha soniya ichida yuboradi. Shunda sahifalar sekinlashmaydi.
"""
import logging
from html import escape

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import translation
from django.utils.html import strip_tags
from django.utils.translation import gettext as _

from . import telegram
from .models import Notification, NotificationKind, Profile

log = logging.getLogger(__name__)
User = get_user_model()


def _name(user):
    return escape(user.get_full_name() or user.username)


def _abs(url):
    return f"{settings.SITE_URL}{url}"


def _task_body(task):
    deadline = task.deadline.astimezone().strftime("%d.%m.%Y %H:%M")
    return (
        f'<a href="{_abs(task.get_absolute_url())}"><b>#{task.pk} {escape(task.title)}</b></a>\n'
        f"{_('Muhimlik')}: {task.get_priority_display()}\n"
        f"{_('Muddat')}: {deadline}"
    )


def push(user, kind, build, url="", show_in_app=True):
    """build() -> (sarlavha, tana_html). Qabul qiluvchining tilida chaqiriladi."""
    if user is None or not user.is_active:
        return None
    prof, _created = Profile.objects.get_or_create(user=user)
    with translation.override(prof.language or settings.LANGUAGE_CODE):
        header, body = build()
    tg_text = f"{header}\n\n{body}" if body else header
    wants_tg = prof.wants_telegram(kind)
    if not show_in_app and not wants_tg:
        return None
    return Notification.objects.create(
        user=user, kind=kind, url=url, show_in_app=show_in_app,
        text=strip_tags(header if not body else f"{header} — {body.splitlines()[0]}"),
        tg_text=tg_text if wants_tg else "",
        tg_status="pending" if wants_tg else "none",
    )


def deliver_pending(limit=50):
    """Navbatdagi Telegram xabarlarini yuboradi. Bot jarayoni har bir siklda chaqiradi."""
    from datetime import timedelta

    from django.utils import timezone
    # Bot uzoq vaqt ishlamagan bo'lsa, eskirgan xabarlarni birdaniga yubormaymiz
    Notification.objects.filter(tg_status="pending", created_at__lt=timezone.now() - timedelta(hours=6)).update(tg_status="expired")
    sent = 0
    qs = Notification.objects.filter(tg_status="pending").select_related("user__profile").order_by("id")[:limit]
    for n in qs:
        chat_id = getattr(getattr(n.user, "profile", None), "telegram_chat_id", None)
        ok = bool(chat_id) and telegram.send_message(chat_id, n.tg_text) is not None
        n.tg_status = "sent" if ok else "failed"
        n.save(update_fields=["tg_status"])
        sent += ok
    return sent


def send_test(profile):
    with translation.override(profile.language):
        text = "✅ " + _("Sinov xabari: TaskCo bot sizga xabar yubora oladi.")
    return telegram.send_message(profile.telegram_chat_id, text) is not None


# ---------- Vazifalar ----------

def _task(user, kind, task, header_fn, extra_fn=None):
    def build():
        body = _task_body(task)
        extra = extra_fn() if extra_fn else ""
        if extra:
            body += f"\n\n{escape(extra)}"
        return header_fn(), body
    push(user, kind, build, task.get_absolute_url())


def task_assigned(task):
    _task(task.assignee, NotificationKind.TASKS, task,
          lambda: "📌 " + _("Sizga yangi vazifa berildi (%(name)s)") % {"name": _name(task.creator)},
          lambda: task.description[:500])


def task_submitted(task):
    _task(task.reviewer, NotificationKind.REVIEW, task,
          lambda: "🔎 " + _("%(name)s ishni tekshiruvga topshirdi") % {"name": _name(task.assignee)})


def task_accepted(task):
    _task(task.assignee, NotificationKind.REVIEW, task,
          lambda: "✅ " + _("Ishingiz qabul qilindi (%(name)s)") % {"name": _name(task.reviewer)})
    if task.creator_id not in (task.reviewer_id, task.assignee_id):
        _task(task.creator, NotificationKind.REVIEW, task, lambda: "✅ " + _("Siz bergan vazifa bajarildi"))


def task_returned(task, reason):
    _task(task.assignee, NotificationKind.REVIEW, task,
          lambda: "↩️ " + _("Ish qayta ishlashga qaytarildi (%(name)s)") % {"name": _name(task.reviewer)},
          lambda: f"{_('Sabab')}: {reason}")


def deadline_soon(task):
    _task(task.assignee, NotificationKind.DEADLINE, task, lambda: "⏰ " + _("Vazifa muddatiga 24 soatdan kam vaqt qoldi"))


def overdue(task):
    _task(task.assignee, NotificationKind.DEADLINE, task, lambda: "🔴 " + _("Vazifa muddati o'tib ketdi"))
    if task.creator_id != task.assignee_id:
        _task(task.creator, NotificationKind.DEADLINE, task,
              lambda: "🔴 " + _("%(name)s vazifasi muddati o'tdi") % {"name": _name(task.assignee)})


def comment_added(comment):
    task = comment.task
    people = {task.creator_id: task.creator, task.assignee_id: task.assignee, task.reviewer_id: task.reviewer}
    people.pop(comment.author_id, None)
    for user in people.values():
        _task(user, NotificationKind.COMMENTS, task,
              lambda: "💬 " + _("%(name)s izoh yozdi") % {"name": _name(comment.author)},
              lambda: comment.text[:500])


# ---------- Takliflar ----------

def _proposal_url(proposal):
    return reverse("proposal_detail", args=[proposal.pk])


def proposal_created(proposal):
    head = proposal.department.head
    if not head:
        return
    push(head, NotificationKind.PROPOSALS, lambda: (
        "💡 " + _("%(name)s yangi taklif berdi") % {"name": _name(proposal.author)},
        f'<a href="{_abs(_proposal_url(proposal))}"><b>{escape(proposal.title)}</b></a>',
    ), _proposal_url(proposal))


def proposal_decided(proposal):
    def build():
        if proposal.status == "approved":
            header = "✅ " + _("Taklifingiz vazifaga aylantirildi")
        else:
            header = "❌ " + _("Taklifingiz rad etildi")
        body = f'<a href="{_abs(_proposal_url(proposal))}"><b>{escape(proposal.title)}</b></a>'
        if proposal.decision_note:
            body += f"\n\n{escape(proposal.decision_note)}"
        return header, body
    push(proposal.author, NotificationKind.PROPOSALS, build, _proposal_url(proposal))


# ---------- Chat ----------

def chat_message(message):
    """Chat xabari faqat "Chat xabarlari" yoqilgan xodimlarga Telegram orqali boradi."""
    room = message.room
    url = reverse("chat_room", args=[room.pk])
    recipients = Profile.objects.filter(notify_chat=True, tg_enabled=True, telegram_chat_id__isnull=False,
                                        user__is_active=True).exclude(user=message.author).select_related("user")
    if room.department_id:
        from django.db.models import Q
        recipients = recipients.filter(Q(department_id=room.department_id) | Q(user_id=room.department.head_id))
    for prof in recipients:
        push(prof.user, NotificationKind.CHAT, lambda: (
            "💬 " + (f"#{escape(room.department.name)}" if room.department_id else _("Umumiy chat"))
            + f" · {_name(message.author)}",
            escape(message.text[:1000]),
        ), url, show_in_app=False)
