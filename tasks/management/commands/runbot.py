"""Telegram bot: xodim akkauntini ulash, /tasks buyrug'i va davriy eslatmalar."""
import logging
import time
from html import escape

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import translation
from django.utils.translation import gettext as _

from tasks import notify, telegram
from tasks.models import OPEN_STATUSES, Profile, Status, Task

from .send_reminders import send_reminders

log = logging.getLogger("taskco.bot")
REMINDER_INTERVAL = 300  # soniya


def help_text(chat_id=None):
    head = "TaskCo bot.\n\n"
    if chat_id:
        head += _("Sizning chat ID: %(id)s") % {"id": f"<code>{chat_id}</code>"} + "\n" + _(
            "Uni saytdagi Profil → Bot sozlamalari bo'limiga kiriting.") + "\n\n"
    return head + _(
        "Akkauntni ulash: saytda Profil sahifasidagi «Telegramni ulash» tugmasini bosing."
    ) + "\n/tasks — " + _("Mening ochiq vazifalarim") + "\n/review — " + _("Qabul qilishim kerak bo'lgan ishlar")


def handle_update(update):
    msg = update.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    prof = Profile.objects.filter(telegram_chat_id=chat_id).first() if chat_id else None
    with translation.override(prof.language if prof else "uz"):
        _handle(update)


def _handle(update):
    msg = update.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    text = (msg.get("text") or "").strip()
    if not chat_id or not text or msg.get("chat", {}).get("type") != "private":
        return
    if text.startswith("/start"):
        parts = text.split(maxsplit=1)
        if len(parts) == 2:
            prof = Profile.objects.filter(telegram_link_code=parts[1]).select_related("user").first()
            if prof:
                Profile.objects.filter(telegram_chat_id=chat_id).exclude(pk=prof.pk).update(telegram_chat_id=None)
                prof.telegram_chat_id = chat_id
                prof.telegram_link_code = ""
                prof.save(update_fields=["telegram_chat_id", "telegram_link_code"])
                name = escape(prof.user.get_full_name() or prof.user.username)
                with translation.override(prof.language):
                    telegram.send_message(chat_id, "✅ " + _("%(name)s, akkauntingiz ulandi. Endi vazifalar haqida xabar olasiz.") % {"name": name})
                return
            telegram.send_message(chat_id, "❌ " + _("Ulash kodi noto'g'ri yoki eskirgan. Saytdan yangi havola oling."))
            return
        telegram.send_message(chat_id, help_text(chat_id))
        return
    prof = Profile.objects.filter(telegram_chat_id=chat_id).select_related("user").first()
    if not prof:
        telegram.send_message(chat_id, help_text(chat_id))
        return
    if text.startswith("/tasks"):
        qs = Task.objects.filter(assignee=prof.user, status__in=(Status.NEW, Status.IN_PROGRESS))
        telegram.send_message(chat_id, _list(_("Ochiq vazifalaringiz"), qs))
    elif text.startswith("/review"):
        qs = Task.objects.filter(reviewer=prof.user, status=Status.REVIEW)
        telegram.send_message(chat_id, _list(_("Qabul qilishingiz kerak bo'lgan ishlar"), qs))
    else:
        telegram.send_message(chat_id, help_text())


def _list(title, qs):
    tasks = list(qs.order_by("deadline")[:20])
    if not tasks:
        return f"<b>{title}</b>\n\n" + _("Hozircha yo'q") + " 🎉"
    lines = [f"<b>{title}</b>\n"]
    for t in tasks:
        url = f"{settings.SITE_URL}{t.get_absolute_url()}"
        flag = "🔴 " if t.is_overdue else ""
        lines.append(f'{flag}<a href="{url}">#{t.pk} {escape(t.title)}</a> · {t.get_priority_display()} · {t.deadline.astimezone().strftime("%d.%m %H:%M")}')
    return "\n".join(lines)


class Command(BaseCommand):
    help = "Telegram botni ishga tushiradi (long polling) va eslatmalarni yuboradi"

    def handle(self, *args, **opts):
        if not settings.TELEGRAM_BOT_TOKEN:
            self.stderr.write("TELEGRAM_BOT_TOKEN berilmagan. Faqat eslatmalar sikli ishlaydi (xabarlar yuborilmaydi).")
        telegram.call("setMyCommands", commands=[
            {"command": "tasks", "description": "Mening ochiq vazifalarim / Мои задачи / My tasks"},
            {"command": "review", "description": "Qabul qilish / На приёмку / To review"},
        ])
        offset = None
        last_reminder = 0.0
        last_ad_sync = 0.0
        self.stdout.write("Bot ishga tushdi")
        while True:
            close_old_connections()
            if time.monotonic() - last_reminder > REMINDER_INTERVAL:
                try:
                    send_reminders()
                except Exception:  # noqa: BLE001
                    log.exception("Eslatmalarni yuborishda xato")
                last_reminder = time.monotonic()
            if settings.LDAP_ENABLED and time.monotonic() - last_ad_sync > settings.LDAP_SYNC_HOURS * 3600:
                last_ad_sync = time.monotonic()
                try:
                    from tasks.ldap import sync_all
                    sync_all()
                except Exception:  # noqa: BLE001
                    log.exception("AD sinxronlashda xato")
            if not settings.TELEGRAM_BOT_TOKEN:
                time.sleep(REMINDER_INTERVAL)
                continue
            try:
                notify.deliver_pending()
            except Exception:  # noqa: BLE001
                log.exception("Bildirishnomalarni yuborishda xato")
            # Qisqa long-polling: navbatdagi bildirishnomalar 3 soniyadan kechikmaydi
            params = {"timeout": 3, "allowed_updates": ["message"]}
            if offset:
                params["offset"] = offset
            updates = telegram.call("getUpdates", http_timeout=15, **params)
            if updates is None:
                time.sleep(5)
                continue
            for upd in updates:
                offset = upd["update_id"] + 1
                try:
                    handle_update(upd)
                except Exception:  # noqa: BLE001
                    log.exception("Xabarni qayta ishlashda xato")
