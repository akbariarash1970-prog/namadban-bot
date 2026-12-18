"""Vercel serverless entrypoint for the Namadban Telegram bot.

Vercel gives a free HTTPS URL with no credit card. This module exposes a
plain WSGI ``app`` (no extra dependencies beyond ``requests``).

Endpoints (all on one function):
    POST  /api/index                  -> Telegram updates (webhook target)
    GET   /api/index                  -> health check: "ok"
    GET   /api/index?action=set&s=... -> call setWebhook using Vercel's own URL
    GET   /api/index?action=del       -> deleteWebhook

Webhook target URL used by Telegram:
    https://<project>.vercel.app/api/index?s=<WEBHOOK_SECRET>

Price alerts are also evaluated on every incoming request (Vercel functions
cannot keep a background thread alive).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests  # noqa: E402

import bot  # noqa: E402

SECRET = os.environ.get("WEBHOOK_SECRET", "").strip()
PUBLIC_URL = (
    os.environ.get("WEBHOOK_BASE_URL") or os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") or os.environ.get("VERCEL_URL") or ""
).rstrip("/")
if PUBLIC_URL and not PUBLIC_URL.startswith("http"):
    PUBLIC_URL = "https://" + PUBLIC_URL


def _api_base() -> str:
    return f"https://api.telegram.org/bot{bot.TOKEN}"


def _route(update: dict) -> None:
    msg = update.get("message") or update.get("edited_message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    text = msg.get("text")
    if chat_id is None or text is None:
        return
    action = bot.route(chat_id, text)
    api = bot.TelegramAPI(bot.TOKEN)
    bot.deliver(api, chat_id, action)


def _run_alerts() -> None:
    """No background threads on Vercel: check alerts opportunistically."""
    try:
        api = bot.TelegramAPI(bot.TOKEN)
        bot.check_alerts_once(api.send_text)
    except Exception:
        pass


def _webhook_url() -> str:
    url = PUBLIC_URL + "/api/index"
    if SECRET:
        url += "?s=" + SECRET
    return url


def app(environ, start_response):
    def reply(code: int, body: str):
        data = body.encode("utf-8")
        start_response(
            f"{code} " + ("OK" if code < 400 else "Error"),
            [("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(data)))],
        )
        return [data]

    method = environ.get("REQUEST_METHOD", "GET").upper()
    query = urllib.parse.parse_qs(environ.get("QUERY_STRING", ""))

    if not bot.TOKEN:
        return reply(500, "TELEGRAM_BOT_TOKEN is not set")

    if method == "POST":
        if SECRET and query.get("s", [""])[0] != SECRET:
            return reply(403, "forbidden")
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
            raw = environ["wsgi.input"].read(length) if length else b"{}"
            update = json.loads(raw.decode("utf-8"))
        except Exception:
            return reply(400, "bad json")
        try:
            _route(update)
        except Exception:
            pass
        _run_alerts()
        return reply(200, "ok")

    # GET
    action = query.get("action", [""])[0]
    if action == "set":
        if SECRET and query.get("s", [""])[0] != SECRET:
            return reply(403, "forbidden")
        url = _webhook_url()
        r = requests.post(
            f"{_api_base()}/setWebhook",
            json={"url": url, "allowed_updates": ["message", "edited_message"]},
            timeout=30,
        ).json()
        return reply(200 if r.get("ok") else 500, json.dumps(r, ensure_ascii=False))
    if action == "del":
        r = requests.post(f"{_api_base()}/deleteWebhook", json={}, timeout=30).json()
        return reply(200, json.dumps(r, ensure_ascii=False))

    return reply(200, "ok")
