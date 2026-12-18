"""Tiny JSON persistence for watchlists and price alerts."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

DEFAULT_PATH = os.environ.get("BOT_DATA_FILE") or str(Path(__file__).with_name("data.json"))
_LOCK = threading.Lock()


def _load(path: str = DEFAULT_PATH) -> dict:
    p = Path(path)
    if not p.exists():
        return {"chats": {}}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {"chats": {}}
    except (ValueError, OSError):
        return {"chats": {}}


def _save(data: dict, path: str = DEFAULT_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _chat(data: dict, chat_id: int) -> dict:
    chats = data.setdefault("chats", {})
    bundle = chats.setdefault(str(chat_id), {"watchlist": [], "alerts": []})
    bundle.setdefault("watchlist", [])
    bundle.setdefault("alerts", [])
    return bundle


def get_watchlist(chat_id: int) -> list[str]:
    with _LOCK:
        return list(_chat(_load(), chat_id)["watchlist"])


def add_watch(chat_id: int, symbol: str) -> bool:
    with _LOCK:
        data = _load()
        bundle = _chat(data, chat_id)
        if any(s.lower() == symbol.lower() for s in bundle["watchlist"]):
            return False
        bundle["watchlist"].append(symbol)
        _save(data)
        return True


def remove_watch(chat_id: int, symbol: str) -> bool:
    with _LOCK:
        data = _load()
        bundle = _chat(data, chat_id)
        before = len(bundle["watchlist"])
        bundle["watchlist"] = [s for s in bundle["watchlist"] if s.lower() != symbol.lower()]
        _save(data)
        return len(bundle["watchlist"]) != before


def add_alert(chat_id: int, symbol: str, direction: str, target: float) -> int:
    with _LOCK:
        data = _load()
        bundle = _chat(data, chat_id)
        alert_id = 1 + max((a.get("id", 0) for a in bundle["alerts"]), default=0)
        bundle["alerts"].append(
            {"id": alert_id, "symbol": symbol, "direction": direction, "target": target, "active": True}
        )
        _save(data)
        return alert_id


def list_alerts(chat_id: int) -> list[dict]:
    with _LOCK:
        return list(_chat(_load(), chat_id)["alerts"])


def remove_alert(chat_id: int, alert_id: int) -> bool:
    with _LOCK:
        data = _load()
        bundle = _chat(data, chat_id)
        before = len(bundle["alerts"])
        bundle["alerts"] = [a for a in bundle["alerts"] if a.get("id") != alert_id]
        _save(data)
        return len(bundle["alerts"]) != before


def all_alerts() -> list[tuple[int, dict]]:
    with _LOCK:
        data = _load()
        out = []
        for chat_id, bundle in (data.get("chats") or {}).items():
            for a in bundle.get("alerts") or []:
                if a.get("active"):
                    out.append((int(chat_id), a))
        return out


def mark_alert_done(chat_id: int, alert_id: int) -> None:
    with _LOCK:
        data = _load()
        for a in _chat(data, chat_id)["alerts"]:
            if a.get("id") == alert_id:
                a["active"] = False
        _save(data)
