"""Market data providers (Yahoo Finance for global + TSETMC for Tehran).

Only dependency: `requests`. All functions raise MarketError on failure so the
bot can show a friendly message.
"""
from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import requests

TIMEOUT = 12
HEADERS = {"User-Agent": "Mozilla/5.0 (AshnaStockBot/1.0)"}


class MarketError(Exception):
    """Raised when a provider cannot return data."""


@dataclass
class Quote:
    symbol: str
    name: str
    price: float | None
    prev_close: float | None
    currency: str = "USD"
    exchange: str = ""
    day_high: float | None = None
    day_low: float | None = None
    volume: float | None = None
    change: float | None = None
    change_pct: float | None = None
    source: str = "yahoo"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_up(self) -> bool:
        return (self.change or 0) > 0


@dataclass
class SearchHit:
    symbol: str
    name: str
    exchange: str = ""
    kind: str = "equity"
    source: str = "yahoo"


# --------------------------------------------------------------------------- #
# Yahoo Finance
# --------------------------------------------------------------------------- #
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
YAHOO_SEARCH = "https://query1.finance.yahoo.com/v1/finance/search"


def _get_json(url: str, params: dict[str, Any] | None = None) -> dict:
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:  # offline, DNS, timeout...
        raise MarketError(f"شبکه در دسترس نیست: {exc}") from exc
    if r.status_code == 404:
        raise MarketError("نماد پیدا نشد.")
    if r.status_code >= 400:
        raise MarketError(f"خطای سرویس داده (کد {r.status_code}).")
    try:
        return r.json()
    except ValueError as exc:
        raise MarketError("پاسخ نامعتبر از سرویس داده.") from exc


def yahoo_quote(symbol: str) -> Quote:
    data = _get_json(YAHOO_CHART.format(symbol=urllib.parse.quote(symbol)), {"range": "1d", "interval": "1m"})
    chart = (data.get("chart") or {})
    if chart.get("error"):
        raise MarketError(str(chart["error"].get("description") or "نماد پیدا نشد."))
    results = chart.get("result") or []
    if not results:
        raise MarketError("نماد پیدا نشد.")
    res = results[0]
    meta = res.get("meta") or {}
    price = meta.get("regularMarketPrice")
    prev = meta.get("previousClose") or meta.get("chartPreviousClose")
    if price is None:
        price = meta.get("postMarketPrice") or meta.get("preMarketPrice")
    if price is None:
        raise MarketError("قیمت لحظهای موجود نیست.")

    change = meta.get("regularMarketChange")
    pct = meta.get("regularMarketChangePercent")
    if change is None and prev:
        change = price - prev
    if pct is None and prev:
        pct = (price - prev) / prev * 100.0

    return Quote(
        symbol=meta.get("symbol") or symbol,
        name=meta.get("shortName") or meta.get("longName") or symbol,
        price=float(price),
        prev_close=float(prev) if prev else None,
        currency=meta.get("currency") or "USD",
        exchange=meta.get("exchangeName") or meta.get("fullExchangeName") or "",
        day_high=meta.get("regularMarketDayHigh"),
        day_low=meta.get("regularMarketDayLow"),
        volume=meta.get("regularMarketVolume"),
        change=change,
        change_pct=pct,
        source="yahoo",
        extra={"market_time": meta.get("regularMarketTime"), "tz": meta.get("exchangeTimezoneName")},
    )


def yahoo_history(symbol: str, range_: str = "1mo", interval: str | None = None) -> tuple[list[int], list[float]]:
    """Return (timestamps, closes) for charting. `range_` in 1d,5d,1mo,3mo,6mo,1y,5y."""
    valid = {"1d", "5d", "1mo", "3mo", "6mo", "1y", "5y", "max"}
    range_ = range_ if range_ in valid else "1mo"
    interval = interval or ("5m" if range_ == "1d" else ("30m" if range_ == "5d" else "1d"))
    data = _get_json(
        YAHOO_CHART.format(symbol=urllib.parse.quote(symbol)),
        {"range": range_, "interval": interval},
    )
    chart = data.get("chart") or {}
    results = chart.get("result") or []
    if not results:
        raise MarketError("دادهٔ نمودار موجود نیست.")
    res = results[0]
    stamps = res.get("timestamp") or []
    closes = (((res.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    pairs = [(t, c) for t, c in zip(stamps, closes) if c is not None]
    if not pairs:
        raise MarketError("دادهٔ نمودار موجود نیست.")
    return [p[0] for p in pairs], [p[1] for p in pairs]


def yahoo_search(query: str, limit: int = 5) -> list[SearchHit]:
    data = _get_json(
        YAHOO_SEARCH,
        {"q": query, "quotesCount": limit, "newsCount": 0, "listsCount": 0, "enableFuzzyQuery": "true"},
    )
    hits: list[SearchHit] = []
    for q in data.get("quotes") or []:
        sym = q.get("symbol")
        if not sym:
            continue
        hits.append(
            SearchHit(
                symbol=sym,
                name=q.get("shortname") or q.get("longname") or sym,
                exchange=q.get("exchDisp") or q.get("exchange") or "",
                kind=q.get("quoteType") or "equity",
                source="yahoo",
            )
        )
    return hits


def yahoo_news(symbol: str, limit: int = 5) -> list[dict[str, str]]:
    data = _get_json(YAHOO_SEARCH, {"q": symbol, "quotesCount": 0, "newsCount": limit})
    out = []
    for n in data.get("news") or []:
        title = n.get("title")
        if not title:
            continue
        out.append(
            {
                "title": title,
                "publisher": n.get("publisher") or "—",
                "link": n.get("link") or "",
                "date": time.strftime("%Y-%m-%d", time.gmtime(n.get("providerPublishTime", 0)))
                if n.get("providerPublishTime")
                else "",
            }
        )
    return out


# --------------------------------------------------------------------------- #
# TSETMC (Tehran Stock Exchange) - Iranian symbols
# --------------------------------------------------------------------------- #
TSETMC_BASE = "https://cdn.tsetmc.com/api"
TSETMC_SEARCH = TSETMC_BASE + "/Instrument/GetInstrumentSearch/{query}"
TSETMC_CLOSING = TSETMC_BASE + "/ClosingPrice/GetClosingPriceInfo/{id}"
TSETMC_CLIENT = TSETMC_BASE + "/ClientType/GetClientType/{id}"
TSETMC_HISTORY = TSETMC_BASE + "/ClosingPrice/GetClosingPriceDailyList/{id}/0"


def tsetmc_search(query: str, limit: int = 5) -> list[SearchHit]:
    data = _get_json(TSETMC_SEARCH.format(query=urllib.parse.quote(query)))
    rows = ((data.get("instrumentSearch") or {}).get("instrumentSearch") or data.get("instrumentSearch") or [])
    hits: list[SearchHit] = []
    for row in rows[: limit * 2]:
        sym = row.get("lVal30") or row.get("symbol")
        if not sym:
            continue
        hits.append(
            SearchHit(
                symbol=sym,
                name=row.get("lVal180") or sym,
                exchange="بورس تهران",
                kind="equity",
                source="tsetmc",
            )
        )
    return hits[:limit]


def _tsetmc_resolve(symbol: str) -> str:
    """Map a Persian symbol to its TSETMC instrument id (insCode)."""
    hits = tsetmc_search(symbol)
    for h in hits:
        if h.symbol == symbol:
            code = _tsetmc_ins_code(symbol)
            if code:
                return code
    raise MarketError("نماد در بورس تهران پیدا نشد.")


def _tsetmc_ins_code(symbol: str) -> str | None:
    data = _get_json(TSETMC_SEARCH.format(query=urllib.parse.quote(symbol)))
    rows = data.get("instrumentSearch") or []
    for row in rows:
        if (row.get("lVal30") or "") == symbol and row.get("insCode"):
            return str(row["insCode"])
    return None


def tsetmc_quote(symbol: str) -> Quote:
    ins = _tsetmc_ins_code(symbol)
    if not ins:
        raise MarketError("نماد در بورس تهران پیدا نشد.")
    data = _get_json(TSETMC_CLOSING.format(id=ins))
    info = data.get("closingPriceInfo") or {}
    price = info.get("pDrCotVal")
    if price is None:
        raise MarketError("قیمت پایانی موجود نیست.")
    price = float(price)
    prev = info.get("pClosing") or info.get("priceYesterday")
    change = info.get("priceChange")
    pct = None
    if change is not None and prev:
        pct = float(change) / float(prev) * 100.0
    return Quote(
        symbol=symbol,
        name=symbol,
        price=price / 10.0,  # rial -> toman
        prev_close=float(prev) / 10.0 if prev else None,
        currency="IRT",
        exchange="بورس تهران",
        day_high=(float(info["pMax"]) / 10.0) if info.get("pMax") else None,
        day_low=(float(info["pMin"]) / 10.0) if info.get("pMin") else None,
        volume=info.get("qTotTran5J") or info.get("zTotTran"),
        change=float(change) / 10.0 if change is not None else None,
        change_pct=pct,
        source="tsetmc",
        extra={"ins_code": ins, "date": info.get("dEven")},
    )


def tsetmc_history(symbol: str) -> tuple[list[int], list[float]]:
    ins = _tsetmc_ins_code(symbol)
    if not ins:
        raise MarketError("نماد در بورس تهران پیدا نشد.")
    data = _get_json(TSETMC_HISTORY.format(id=ins))
    rows = data.get("closingPriceDaily") or []
    rows = rows[-90:]
    stamps, closes = [], []
    for i, row in enumerate(rows):
        p = row.get("pClosing") or row.get("pDrCotVal")
        if p:
            stamps.append(i)
            closes.append(float(p) / 10.0)
    if not closes:
        raise MarketError("تاریخچهٔ قیمت موجود نیست.")
    return stamps, closes


# --------------------------------------------------------------------------- #
# Dispatch (Persian -> TSETMC, otherwise -> Yahoo)
# --------------------------------------------------------------------------- #
def is_tehran_symbol(symbol: str) -> bool:
    from utils import has_persian

    return has_persian(symbol)


def quote(symbol: str) -> Quote:
    if is_tehran_symbol(symbol):
        return tsetmc_quote(symbol)
    return yahoo_quote(symbol)


def search(query: str, limit: int = 5) -> list[SearchHit]:
    from utils import has_persian

    if has_persian(query):
        return tsetmc_search(query, limit)
    return yahoo_search(query, limit)


def history(symbol: str, range_: str = "1mo") -> tuple[list[int], list[float]]:
    if is_tehran_symbol(symbol):
        return tsetmc_history(symbol)
    return yahoo_history(symbol, range_)


def news(symbol: str, limit: int = 5) -> list[dict[str, str]]:
    return yahoo_news(symbol, limit)


# --------------------------------------------------------------------------- #
# Chart image (QuickChart - no local rendering needed)
# --------------------------------------------------------------------------- #
def quickchart_url(labels: list[str], values: list[float], title: str = "") -> str:
    up = bool(values) and values[-1] >= values[0]
    color = "#16a34a" if up else "#dc2626"
    config = {
        "type": "line",
        "data": {
            "labels": labels,
            "datasets": [
                {
                    "label": title or "price",
                    "data": values,
                    "borderColor": color,
                    "backgroundColor": color + "22",
                    "borderWidth": 2,
                    "fill": True,
                    "pointRadius": 0,
                    "tension": 0.25,
                }
            ],
        },
        "options": {
            "element": {"font": {"family": "Tahoma"}},
            "plugins": {"legend": {"display": False}},
            "scales": {
                "xAxes": [{"gridLines": {"display": False}, "ticks": {"maxTicksLimit": 6}}],
                "yAxes": [{"ticks": {"beginAtZero": False}}],
            },
        },
    }
    return "https://quickchart.io/chart?w=900&h=420&bkg=white&c=" + urllib.parse.quote(
        json.dumps(config, separators=(",", ":"))
    )
