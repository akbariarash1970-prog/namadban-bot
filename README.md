# 📊 نمادبان — Namadban Bot

ربات تلگرام بورسی · **[@Namad_ban_Bot](https://t.me/Namad_ban_Bot)**

Telegram bot for live stock quotes, charts, news, watchlists and price alerts —
global markets (Yahoo Finance) **and** Tehran Stock Exchange (TSETMC, Persian symbols).

## Features

| Command | Description |
|---|---|
| `/price AAPL` یا `/price فولاد` | قیمت لحظه‌ای، تغییر روز، حجم، بازهٔ روز |
| `/chart AAPL 1mo` | نمودار قیمت (5d, 1mo, 3mo, 6mo, 1y, 5y) |
| `/news AAPL` | آخرین خبرها |
| `/search Apple` | جست‌وجوی نماد |
| `/watch add/remove/list` | دیده‌بان شخصی |
| `/alert AAPL بالا 200` | هشدار قیمتی (بالا/پایین) |
| `/alerts` · `/delalert 2` | مدیریت هشدارها |

Send a bare symbol (e.g. `AAPL`) and the bot replies with its quote.
Persian/ASCII digits and Persian keywords (`قیمت`, `نمودار`, `خبر`, `جستجو`, `دیده‌بان`, `هشدار`) are also accepted.

## Deploy on Vercel (free, NO credit card) — recommended

1. [vercel.com](https://vercel.com) → sign in with GitHub → **Add New → Project** → import `namadban-bot`.
2. Settings: Framework Preset `Other`, Root Directory `.`, Build Command empty, Output Directory empty.
3. Environment Variables:

| Key | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | token from @BotFather |
| `WEBHOOK_SECRET` | any random string (e.g. `namadban-secret-2026`) |

4. Deploy → your URL is `https://<project>.vercel.app`.
5. Register the webhook (open in a browser):

```
https://<project>.vercel.app/api/index?action=set&s=<WEBHOOK_SECRET>
```

Should return `{"ok":true,...}`. Then send `/start` to @Namad_ban_Bot.

Endpoints: `POST /api/index?s=<secret>` (Telegram webhook), `GET /api/index` (health),
`GET /api/index?action=del&s=<secret>` (delete webhook).

Note: on Vercel there is no background thread, so price alerts are evaluated on each
incoming update (and watchlists/alerts live in `/tmp`, reset on cold start).

## Deploy on Render (requires a card for verification)

1. Push this folder to a GitHub repo (or upload as a zip via Render's "Public Git repository").
2. Render → **New + → Web Service** → connect the repo.
   - **Runtime:** Python
   - **Build command:** `pip install -r requirements.txt`
   - **Start command:** `python3 webhook_server.py`
   - **Plan:** Free
3. Add Environment Variables:

| Key | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | token from @BotFather |
| `WEBHOOK_BASE_URL` | `https://<your-service>.onrender.com` (no trailing slash) |
| `WEBHOOK_SECRET` | any random string (optional but recommended) |
| `BOT_DATA_FILE` | `/tmp/data.json` |
| `ALERT_INTERVAL` | `60` |

4. Deploy. Once live, open in a browser:
   `https://<your-service>.onrender.com/set-webhook` → should return `{"ok":true,...}`
5. Open @Namad_ban_Bot in Telegram and send `/start`.

> Render free instances sleep after ~15 min idle; the first message afterwards
> may take 30–50 s to answer. The `/` and `/health` endpoints return `200 ok`
> for uptime pings.

`render.yaml` in this folder lets you use **Blueprint** deploy instead (one click).

## Run locally / on your own server (long-poll mode)

```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN="123456:ABC..."
python3 bot.py
```

Optional env vars:

| Var | Default | Meaning |
|---|---|---|
| `BOT_DATA_FILE` | `data.json` | where watchlists/alerts are stored |
| `ALERT_INTERVAL` | `60` | seconds between alert checks |
| `BOT_TRANSPORT` | `long-poll` | set `dryrun` to test without Telegram |
| `PORT` | `8080` | port for `webhook_server.py` |
| `WEBHOOK_SECRET` | *(empty)* | secret path segment: `/webhook/<secret>` |

## Files

- `bot.py` — handlers, dispatcher (`route`), Telegram long-poll loop, alert worker
- `webhook_server.py` — HTTP server for webhook mode (Render / any PaaS)
- `render.yaml` — Render blueprint
- `stocks.py` — Yahoo Finance + TSETMC providers, QuickChart URL builder
- `storage.py` — thread-safe JSON store (watchlists, alerts)
- `utils.py` — formatting/number helpers
- `tests/test_route.py` — offline tests with mocked market data

```bash
python3 tests/test_route.py     # → ALL TESTS PASSED
```

## Notes

- Alerts are checked every `ALERT_INTERVAL` seconds; a triggered alert fires once and is then deactivated.
- On Render free, files written outside are ephemeral — watchlists/alerts reset when the instance restarts. For durable storage, mount a Render Disk or switch to a database.
- Quotes are delayed by the upstream data source (Yahoo/TSETMC) and may be unavailable during closed markets.
- Everything here is informational/educational only and **not investment advice**.
