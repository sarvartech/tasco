"""Xodimlarga Telegram orqali bildirishnoma yuborish."""
from html import escape

from django.conf import settings

from . import telegram
from .models import Profile


def _chat_id(user):
    if user is None:
        return None
    profile = Profile.objects.filter(user=user).only("telegram_chat_id").first()
    return profile.telegram_chat_id if profile else None


def _task_line(task):
    url = f"{settings.SITE_URL}{task.get_absolute_url()}"
    deadline = task.deadline.astimezone().strftime("%d.%m.%Y %H:%M")
    return (
        f'<a href="{url}"><b>#{task.pk} {escape(task.title)}</b></a>\n'
        f"Muhimlik: {task.get_priority_display()}\n"
        f"Muddat: {deadline}"
    )


def _name(user):
    return escape(user.get_full_name() or user.username)


def send(user, header, task, extra=""):
    chat_id = _chat_id(user)
    if not chat_id:
        return
    text = f"{header}\n\n{_task_line(task)}"
    if extra:
        text += f"\n\n{escape(extra)}"
    telegram.send_message(chat_id, text)


def task_assigned(task):
    send(task.assignee, f"📌 Sizga yangi vazifa berildi ({_name(task.creator)})", task, task.description[:500])


def task_submitted(task):
    send(task.reviewer, f"🔎 {_name(task.assignee)} ishni tekshiruvga topshirdi", task)


def task_accepted(task):
    send(task.assignee, f"✅ Ishingiz qabul qilindi ({_name(task.reviewer)})", task)
    if task.creator_id not in (task.reviewer_id, task.assignee_id):
        send(task.creator, "✅ Siz bergan vazifa bajarildi", task)


def task_returned(task, reason):
    send(task.assignee, f"↩️ Ish qayta ishlashga qaytarildi ({_name(task.reviewer)})", task, f"Sabab: {reason}")


def deadline_soon(task):
    send(task.assignee, "⏰ Vazifa muddatiga 24 soatdan kam vaqt qoldi", task)


def overdue(task):
    send(task.assignee, "🔴 Vazifa muddati o'tib ketdi", task)
    if task.creator_id != task.assignee_id:
        send(task.creator, f"🔴 {_name(task.assignee)} vazifasi muddati o'tdi", task)
