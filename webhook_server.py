"""Webhook HTTP server for the Namadban Telegram bot (Render / any PaaS).

Render free plan gives one HTTP port and expects the process to listen on
``$PORT``. This module runs a tiny threaded HTTP server that:

*   ``GET  /``          -> health check ("ok") so Render / uptime pings succeed
*   ``POST /webhook``   -> receives Telegram updates, replies via Bot API
*   ``GET  /set-webhook``  (optional, needs ``WEBHOOK_SECRET``) sets the webhook
*   ``GET  /del-webhook``  removes the webhook

A background thread checks price alerts every ``ALERT_INTERVAL`` seconds.

Run:
    export TELEGRAM_BOT_TOKEN="123456:ABC..."
    export WEBHOOK_BASE_URL="https://your-app.onrender.com"   # without trailing /
    python3 webhook_server.py
"""
from __future__ import annotations

import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

import bot
import storage

log = logging.getLogger("stock-bot.webhook")

PORT = int(os.environ.get("PORT", "8080"))
SECRET_PATH = os.environ.get("WEBHOOK_SECRET", "").strip()
WEBHOOK_PATH = "/webhook" + (f"/{SECRET_PATH}" if SECRET_PATH else "")
WEBHOOK_BASE_URL = os.environ.get("WEBHOOK_BASE_URL", "").rstrip("/")


def _api_base() -> str:
    return f"https://api.telegram.org/bot{bot.TOKEN}"


def send_text(chat_id: int, text: str) -> None:
    requests.post(
        f"{_api_base()}/sendMessage",
        json={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=40,
    )


def send_photo(chat_id: int, photo: str, caption: str) -> None:
    requests.post(
        f"{_api_base()}/sendPhoto",
        json={"chat_id": chat_id, "photo": photo, "caption": caption, "parse_mode": "HTML"},
        timeout=40,
    )


def handle_update(update: dict) -> None:
    """Route one Telegram update and deliver the reply through the Bot API."""
    msg = update.get("message") or update.get("edited_message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    text = msg.get("text")
    if chat_id is None or text is None:
        return
    action = bot.route(chat_id, text)
    if action.get("photo"):
        send_photo(chat_id, action["photo"], action.get("caption") or action.get("text") or "")
    elif action.get("text"):
        send_text(chat_id, action["text"])


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code: int, body: str, content_type: str = "text/plain; charset=utf-8") -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/health", "/healthz"):
            return self._send(200, "ok")
        if path == "/set-webhook":
            if not WEBHOOK_BASE_URL:
                return self._send(400, "WEBHOOK_BASE_URL is not set")
            url = WEBHOOK_BASE_URL + WEBHOOK_PATH
            r = requests.post(
                f"{_api_base()}/setWebhook",
                json={"url": url, "allowed_updates": ["message", "edited_message"]},
                timeout=40,
            ).json()
            log.info("setWebhook -> %s", r)
            return self._send(200 if r.get("ok") else 500, json.dumps(r, ensure_ascii=False))
        if path == "/del-webhook":
            r = requests.post(f"{_api_base()}/deleteWebhook", json={}, timeout=40).json()
            log.info("deleteWebhook -> %s", r)
            return self._send(200, json.dumps(r, ensure_ascii=False))
        return self._send(404, "not found")

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path != WEBHOOK_PATH:
            return self._send(404, "not found")
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            update = json.loads(raw.decode("utf-8"))
        except Exception:
            return self._send(400, "bad json")
        # Telegram only needs a fast 200; do the work in a background thread.
        threading.Thread(target=self._safe_handle, args=(update,), daemon=True).start()
        return self._send(200, "ok")

    @staticmethod
    def _safe_handle(update: dict) -> None:
        try:
            handle_update(update)
        except Exception:
            log.exception("failed to handle update")

    def log_message(self, fmt: str, *args) -> None:  # quieter access logs
        log.info("%s - %s", self.address_string(), fmt % args)


def main() -> None:
    if not bot.TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set.")
    # Free the webhook/polling slot so Telegram delivers to our HTTPS endpoint.
    try:
        requests.post(f"{_api_base()}/deleteWebhook", json={}, timeout=20)
    except Exception:
        log.warning("could not call deleteWebhook at startup")
    threading.Thread(target=bot._alert_loop, args=(send_text,), daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    log.info("webhook server listening on 0.0.0.0:%s (path %s)", PORT, WEBHOOK_PATH)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
