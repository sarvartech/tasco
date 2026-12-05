"""Telegram Bot API bilan ishlash uchun minimal yordamchi (tashqi kutubxonasiz)."""
import logging

import requests
from django.conf import settings

log = logging.getLogger(__name__)
API = "https://api.telegram.org/bot{token}/{method}"


def call(method, http_timeout=15, **params):
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return None
    try:
        resp = requests.post(API.format(token=token, method=method), json=params, timeout=http_timeout)
        data = resp.json()
        if not data.get("ok"):
            log.warning("Telegram %s xatosi: %s", method, data.get("description"))
            return None
        return data.get("result")
    except (requests.RequestException, ValueError) as exc:
        log.warning("Telegram %s ulanish xatosi: %s", method, exc)
        return None


def send_message(chat_id, text):
    if not chat_id:
        return None
    return call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True)
