"""Ashna Stock Bot — a Telegram bot for stock prices, charts, news and alerts.

Run:
    export TELEGRAM_BOT_TOKEN="123456:ABC..."
    python3 bot.py

Transport modes
---------------
* long-poll (default): the bot calls the Telegram Bot API itself.
* dry-run (`BOT_TRANSPORT=dryrun`): no network; messages are printed and kept
  in memory. Used for unit tests and for relaying replies through a connector.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable, Iterable

import requests

import stocks
import storage
from utils import esc, fa_digits, fmt_num, fmt_pct, fmt_volume, normalize_symbol

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("stock-bot")

API = "https://api.telegram.org/bot{token}/{method}"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TRANSPORT = os.environ.get("BOT_TRANSPORT", "long-poll").strip().lower()
ALERT_INTERVAL = int(os.environ.get("ALERT_INTERVAL", "60"))

BOT_NAME = "نمادبان"
BOT_USERNAME = os.environ.get("BOT_USERNAME", "Namad_ban_Bot").lstrip("@")
BOT_LINK = f"https://t.me/{BOT_USERNAME}"

DISCLAIMER = "ℹ️ این اطلاعات فقط جنبهٔ آموزشی دارد و توصیهٔ سرمایه‌گذاری نیست."

RANGES = {"1d": "۱ روز", "5d": "۵ روز", "1mo": "۱ ماه", "3mo": "۳ ماه", "6mo": "۶ ماه", "1y": "۱ سال", "5y": "۵ سال"}

HELP = (
    f"📊 <b>{BOT_NAME}</b> — ربات بورسی\n"
    f"👤 <a href=\"{BOT_LINK}\">@{BOT_USERNAME}</a>\n\n"
    "<b>دستورها</b>\n"
    "• <code>/price نماد</code> — قیمت لحظه‌ای (مثلاً <code>/price AAPL</code> یا <code>/price فولاد</code>)\n"
    "• <code>/chart نماد [بازه]</code> — نمودار قیمت؛ بازه‌ها: 1d, 5d, 1mo, 3mo, 6mo, 1y, 5y\n"
    "• <code>/news نماد</code> — آخرین خبرها\n"
    "• <code>/search نام</code> — جست‌وجوی نماد\n"
    "• <code>/watch add|remove نماد</code> و <code>/watch</code> — دیده‌بان\n"
    "• <code>/alert نماد بالا|پایین قیمت</code> — هشدار قیمتی\n"
    "• <code>/alerts</code> و <code>/delalert شماره</code> — مدیریت هشدارها\n\n"
    "همچنین می‌توانید فقط نام نماد را بفرستید تا قیمت آن را بگیرید.\n\n" + DISCLAIMER
)


# --------------------------------------------------------------------------- #
# Text builders
# --------------------------------------------------------------------------- #
def render_quote(q: stocks.Quote) -> str:
    cur = {"USD": "$", "IRR": "ریال", "IRT": "تومان", "EUR": "€", "GBP": "£"}.get(q.currency, q.currency)
    unit = "" if cur in ("$", "€", "£") else " " + cur
    prefix = cur if cur in ("$", "€", "£") else ""

    lines = [f"<b>{esc(q.name)}</b>  <code>{esc(q.symbol)}</code>"]
    lines.append(f"💵 قیمت: <b>{prefix}{fmt_num(q.price)}{unit}</b>")
    if q.change is not None:
        sign = "+" if q.change > 0 else ""
        lines.append(f"📈 تغییر: {fmt_pct(q.change_pct)}  (<code>{sign}{fmt_num(q.change)}{unit}</code>)")
    if q.prev_close is not None:
        lines.append(f"🧾 قیمت پایانی قبل: {prefix}{fmt_num(q.prev_close)}{unit}")
    if q.day_low is not None or q.day_high is not None:
        lines.append(f"📉 بازهٔ روز: {fmt_num(q.day_low)} – {fmt_num(q.day_high)}")
    if q.volume:
        lines.append(f"🔁 حجم: {fmt_volume(q.volume)}")
    if q.exchange:
        lines.append(f"🏛 بازار: {esc(q.exchange)}")
    lines.append("")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def render_search(hits: Iterable[stocks.SearchHit]) -> str:
    rows = ["🔎 <b>نتایج جست‌وجو</b>"]
    for i, h in enumerate(hits, 1):
        rows.append(f"{i}. <code>{esc(h.symbol)}</code> — {esc(h.name)} <i>{esc(h.exchange)}</i>")
    rows.append("\nبرای دیدن قیمت: <code>/price نماد</code>")
    return "\n".join(rows)


def render_news(symbol: str, items: list[dict[str, str]]) -> str:
    if not items:
        return f"خبری برای <code>{esc(symbol)}</code> پیدا نشد."
    rows = [f"📰 <b>آخرین خبرها: {esc(symbol)}</b>", ""]
    for it in items:
        date = f" · {esc(it['date'])}" if it.get("date") else ""
        title = esc(it["title"])
        line = f"• <a href=\"{esc(it['link'])}\">{title}</a> — <i>{esc(it['publisher'])}</i>{date}" if it.get("link") else f"• {title}{date}"
        rows.append(line)
    rows.append("\n" + DISCLAIMER)
    return "\n".join(rows)


def render_watch(chat_id: int) -> str:
    items = storage.get_watchlist(chat_id)
    if not items:
        return "دیده‌بان خالی است. با <code>/watch add نماد</code> اضافه کنید."
    rows = ["⭐️ <b>دیده‌بان شما</b>", ""]
    for sym in items:
        try:
            q = stocks.quote(sym)
            rows.append(f"• <code>{esc(sym)}</code> — {fmt_num(q.price)} {fmt_pct(q.change_pct)}")
        except stocks.MarketError:
            rows.append(f"• <code>{esc(sym)}</code> — ⚠️ دریافت قیمت ناموفق")
    rows.append("\n" + DISCLAIMER)
    return "\n".join(rows)


# --------------------------------------------------------------------------- #
# Command handlers
# --------------------------------------------------------------------------- #
def _args(text: str) -> list[str]:
    parts = (text or "").strip().split()
    return parts[1:]


def handle_price(chat_id: int, args: list[str]) -> dict:
    if not args:
        return {"text": "نام نماد را بدهید؛ مثلاً <code>/price AAPL</code> یا <code>/price فولاد</code>."}
    symbol = normalize_symbol(args[0])
    try:
        return {"text": render_quote(stocks.quote(symbol))}
    except stocks.MarketError as exc:
        return {"text": f"❌ {esc(exc)}\nنام نماد را با <code>/search</code> پیدا کنید."}


def handle_chart(chat_id: int, args: list[str]) -> dict:
    if not args:
        return {"text": "مثلاً <code>/chart AAPL 1mo</code>"}
    symbol = normalize_symbol(args[0])
    range_ = (args[1].lower() if len(args) > 1 else "1mo")
    if range_ not in RANGES:
        return {"text": "بازهٔ مجاز: " + ", ".join(RANGES)}
    try:
        stamps, closes = stocks.history(symbol, range_)
        try:
            q = stocks.quote(symbol)
            title = q.name
        except stocks.MarketError:
            title = symbol
        labels = [time.strftime("%m-%d", time.gmtime(t)) if isinstance(t, int) and t > 1_000_000 else str(i + 1) for i, t in enumerate(stamps)]
        url = stocks.quickchart_url(labels, closes, title)
        caption = f"📈 <b>{esc(title)}</b> (<code>{esc(symbol)}</code>) — بازهٔ {RANGES[range_]}"
        return {"photo": url, "caption": caption, "text": caption}
    except stocks.MarketError as exc:
        return {"text": f"❌ {esc(exc)}"}


def handle_news(chat_id: int, args: list[str]) -> dict:
    if not args:
        return {"text": "مثلاً <code>/news TSLA</code>"}
    symbol = normalize_symbol(args[0])
    try:
        return {"text": render_news(symbol, stocks.news(symbol, 5))}
    except stocks.MarketError as exc:
        return {"text": f"❌ {esc(exc)}"}


def handle_search(chat_id: int, args: list[str]) -> dict:
    query = " ".join(args).strip()
    if not query:
        return {"text": "مثلاً <code>/search Apple</code> یا <code>/search فولاد</code>"}
    try:
        hits = stocks.search(query, 5)
    except stocks.MarketError as exc:
        return {"text": f"❌ {esc(exc)}"}
    if not hits:
        return {"text": "نتیجه‌ای پیدا نشد."}
    return {"text": render_search(hits)}


def handle_watch(chat_id: int, args: list[str]) -> dict:
    if not args:
        return {"text": render_watch(chat_id)}
    action = args[0].lower()
    if action in ("add", "افزودن") and len(args) > 1:
        sym = normalize_symbol(args[1])
        added = storage.add_watch(chat_id, sym)
        return {"text": f"✅ <code>{esc(sym)}</code> به دیده‌بان اضافه شد." if added else f"<code>{esc(sym)}</code> از قبل در دیده‌بان بود."}
    if action in ("remove", "del", "حذف") and len(args) > 1:
        sym = normalize_symbol(args[1])
        ok = storage.remove_watch(chat_id, sym)
        return {"text": f"🗑 <code>{esc(sym)}</code> حذف شد." if ok else f"<code>{esc(sym)}</code> در دیده‌بان نبود."}
    if action == "list":
        return {"text": render_watch(chat_id)}
    return {"text": "استفاده: <code>/watch add نماد</code> / <code>/watch remove نماد</code> / <code>/watch</code>"}


def handle_alert(chat_id: int, args: list[str]) -> dict:
    if len(args) < 3:
        return {"text": "استفاده: <code>/alert AAPL بالا 200</code> یا <code>/alert AAPL پایین 150</code>"}
    sym = normalize_symbol(args[0])
    word = args[1].lower()
    if word in ("بالا", "up", "above"):
        direction = "above"
    elif word in ("پایین", "down", "below"):
        direction = "below"
    else:
        return {"text": "جهت باید «بالا» یا «پایین» باشد."}
    try:
        target = float(args[2].replace(",", ""))
    except ValueError:
        return {"text": "قیمت هدف باید عدد باشد."}
    alert_id = storage.add_alert(chat_id, sym, direction, target)
    verb = "بالاتر از" if direction == "above" else "پایین‌تر از"
    return {"text": f"🔔 هشدار #{alert_id} ثبت شد: <code>{esc(sym)}</code> {verb} {fmt_num(target)}"}


def handle_alerts(chat_id: int, args: list[str]) -> dict:
    alerts = storage.list_alerts(chat_id)
    if not alerts:
        return {"text": "هیچ هشداری ثبت نشده است."}
    rows = ["🔔 <b>هشدارهای شما</b>", ""]
    for a in alerts:
        state = "فعال" if a.get("active") else "اجراشده"
        arrow = "⬆️" if a["direction"] == "above" else "⬇️"
        rows.append(f"#{a['id']} — <code>{esc(a['symbol'])}</code> {arrow} {fmt_num(a['target'])} ({state})")
    rows.append("\nبرای حذف: <code>/delalert شماره</code>")
    return {"text": "\n".join(rows)}


def handle_delalert(chat_id: int, args: list[str]) -> dict:
    if not args or not args[0].lstrip("#").isdigit():
        return {"text": "مثلاً <code>/delalert 2</code>"}
    ok = storage.remove_alert(chat_id, int(args[0].lstrip("#")))
    return {"text": "🗑 هشدار حذف شد." if ok else "هشدار با این شماره پیدا نشد."}


def handle_text(chat_id: int, text: str) -> dict:
    """Plain text: treat as a symbol if it looks like one, otherwise show help."""
    raw = (text or "").strip()
    if not raw or raw.startswith("/"):
        return {"text": HELP}
    if len(raw) <= 12 and " " not in raw:
        symbol = normalize_symbol(raw)
        try:
            return {"text": render_quote(stocks.quote(symbol))}
        except stocks.MarketError:
            pass
    return {"text": HELP}


COMMANDS: dict[str, Callable[[int, list[str]], dict]] = {
    "price": handle_price,
    "p": handle_price,
    "قیمت": handle_price,
    "chart": handle_chart,
    "نمودار": handle_chart,
    "news": handle_news,
    "خبر": handle_news,
    "search": handle_search,
    "جستجو": handle_search,
    "watch": handle_watch,
    "دیده‌بان": handle_watch,
    "alert": handle_alert,
    "هشدار": handle_alert,
    "alerts": handle_alerts,
    "هشدارها": handle_alerts,
    "delalert": handle_delalert,
}


def route(chat_id: int, text: str) -> dict:
    """Pure dispatcher: returns the outgoing action for a message (no I/O to Telegram)."""
    body = (text or "").strip()
    if not body.startswith("/"):
        return handle_text(chat_id, body)
    head, *args = body.split(None, 1)
    cmd = head[1:].split("@", 1)[0].lower()
    rest = args[0].split() if args else []
    if cmd in ("start", "help", "راهنما"):
        return {"text": HELP}
    handler = COMMANDS.get(cmd)
    if not handler:
        return {"text": f"دستور <code>/{esc(cmd)}</code> شناخته نشد.\n\n{HELP}"}
    try:
        return handler(chat_id, rest)
    except Exception as exc:  # never crash on a single message
        log.exception("handler failed for %s", cmd)
        return {"text": f"❌ خطای غیرمنتظره: {esc(exc)}"}


# --------------------------------------------------------------------------- #
# Alerts worker
# --------------------------------------------------------------------------- #
def check_alerts_once(send: Callable[[int, str], None]) -> int:
    """Evaluate all active alerts, send messages and deactivate triggered ones."""
    fired = 0
    for chat_id, alert in storage.all_alerts():
        try:
            q = stocks.quote(alert["symbol"])
        except stocks.MarketError:
            continue
        price = q.price
        hit = (alert["direction"] == "above" and price >= alert["target"]) or (
            alert["direction"] == "below" and price <= alert["target"]
        )
        if hit:
            arrow = "⬆️" if alert["direction"] == "above" else "⬇️"
            send(
                chat_id,
                f"🔔 <b>هشدار قیمتی</b>\n<code>{esc(alert['symbol'])}</code> {arrow} به {fmt_num(price)} رسید.\n"
                f"هدف: {fmt_num(alert['target'])}\n\n{DISCLAIMER}",
            )
            storage.mark_alert_done(chat_id, alert["id"])
            fired += 1
    return fired


def _alert_loop(send: Callable[[int, str], None]) -> None:
    while True:
        time.sleep(ALERT_INTERVAL)
        try:
            n = check_alerts_once(send)
            if n:
                log.info("fired %d alerts", n)
        except Exception:
            log.exception("alert loop error")


# --------------------------------------------------------------------------- #
# Telegram transports
# --------------------------------------------------------------------------- #
class TelegramAPI:
    def __init__(self, token: str):
        self.token = token

    def call(self, method: str, **payload) -> dict:
        r = requests.post(API.format(token=self.token, method=method), json=payload, timeout=40)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram error: {data.get('description')}")
        return data.get("result")

    def send_text(self, chat_id: int, text: str, reply_to: int | None = None) -> None:
        self.call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True)

    def send_photo(self, chat_id: int, photo: str, caption: str) -> None:
        self.call("sendPhoto", chat_id=chat_id, photo=photo, caption=caption, parse_mode="HTML")

    def updates(self, offset: int | None) -> list[dict]:
        payload = {"timeout": 30, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        return self.call("getUpdates", **payload) or []


def deliver(api: TelegramAPI, chat_id: int, action: dict) -> None:
    if action.get("photo"):
        api.send_photo(chat_id, action["photo"], action.get("caption") or action.get("text") or "")
    elif action.get("text"):
        api.send_text(chat_id, action["text"])


def run_long_poll(api: TelegramAPI) -> None:
    offset = None
    log.info("bot started (long-poll)")
    threading.Thread(target=_alert_loop, args=(api.send_text,), daemon=True).start()
    while True:
        try:
            for upd in api.updates(offset):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or {}
                chat_id = (msg.get("chat") or {}).get("id")
                text = msg.get("text")
                if chat_id is None or text is None:
                    continue
                deliver(api, chat_id, route(chat_id, text))
        except KeyboardInterrupt:
            log.info("stopped")
            return
        except Exception:
            log.exception("polling error, retrying in 3s")
            time.sleep(3)


def main() -> None:
    if TRANSPORT == "dryrun":
        print(route(1, "/start")["text"])
        return
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Export it first, e.g.\n  export TELEGRAM_BOT_TOKEN='123:ABC'")
    run_long_poll(TelegramAPI(TOKEN))


if __name__ == "__main__":
    main()
