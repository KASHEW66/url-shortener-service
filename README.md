# url-shortener-service

A self-hostable URL shortener with click analytics. It has a JSON API and a minimal web UI,
and is packaged as a Docker container with a GitHub Actions pipeline that tests the code,
builds the image and smoke-tests the running container.

| Shorten | Stats (demo clicks) |
|---|---|
| ![Home](docs/home.png) | ![Stats](docs/stats.png) |

## Features

- Random 7-character codes (62⁷ ≈ 3.5 trillion), or custom aliases like `/diwali-sale`
- Optional expiry. Expired or disabled links return **410 Gone** with a readable page.
- Click analytics: total clicks, unique visitors, clicks per day, top referrers and device
  type. Bots are recorded but kept out of the headline numbers.
- **No IP addresses stored.** Visitors are counted with a salted SHA-256 hash.
- **Safe redirects:** only http/https, no `javascript:` URLs, no links into localhost,
  private ranges or cloud metadata endpoints (`169.254.169.254`), no embedded
  credentials, and no shortening a short link.
- Per-client rate limit on link creation (token bucket, returns `429` with `Retry-After`)
- Optional API key for creating and disabling links
- Correct client IP, scheme and host behind a reverse proxy (opt-in, via Werkzeug's `ProxyFix`)
- `/healthz` endpoint, Docker `HEALTHCHECK`, non-root container user, data on a volume

## Tech stack

Python 3.11+, Flask, SQLite (WAL mode), gunicorn, Docker, GitHub Actions, pytest

## Architecture

```
            ┌──────────────── container ────────────────┐
client ───► │ gunicorn ─► Flask app                     │
            │              ├─ routes.py   API + pages   │
            │              ├─ links.py    validate, create, resolve
            │              ├─ analytics.py click recording + stats
            │              └─ ratelimit.py token bucket │
            │                        │                  │
            │                 /data/links.sqlite ◄──────┼── named volume
            └───────────────────────────────────────────┘
```

One gunicorn worker with 8 threads. SQLite handles one writer at a time and the rate
limiter lives in memory, so a single process keeps both correct. That's plenty for a
personal or small-team shortener. Scaling out would mean moving to PostgreSQL and Redis
(see below).

## API

| Method | Path | Body / params | Returns |
|---|---|---|---|
| POST | `/api/links` | `{"url", "alias"?, "expires_in_days"?}` | `201` link object |
| GET | `/api/links/<code>` | `?days=30` | link + stats |
| DELETE | `/api/links/<code>` | | `204` (link is disabled, history kept) |
| GET | `/<code>` | | `302` to target, `404` or `410` |
| GET | `/stats/<code>` | | HTML stats page |
| GET | `/healthz` | | `{"status": "ok"}` |

```bash
curl -s -X POST localhost:8000/api/links \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://github.com/KASHEW66", "alias": "kashew"}'
```
```json
{"code": "kashew", "short_url": "http://localhost:8000/kashew", "target_url": "https://github.com/KASHEW66",
 "created_at": "2026-11-28T17:39:03Z", "expires_at": null, "disabled": false}
```

```bash
curl -s localhost:8000/api/links/kashew
```
```json
{"code": "kashew", "...": "...",
 "stats": {"total_clicks": 2, "unique_visitors": 2, "bot_clicks": 0,
           "devices": {"desktop": 1, "mobile": 1},
           "top_referrers": [{"source": "twitter.com", "clicks": 1}, {"source": "linkedin.com", "clicks": 1}],
           "clicks_by_day": [{"day": "2026-11-28", "clicks": 2}]}}
```

When `API_KEY` is set, `POST` and `DELETE` need an `X-API-Key` header and the web form is
turned off.

## Running it

**Docker**

```bash
git clone https://github.com/KASHEW66/url-shortener-service.git
cd url-shortener-service
cp .env.example .env        # set VISITOR_SALT, optionally API_KEY
docker compose up -d --build
# http://localhost:8000
```

**Locally**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
flask --app wsgi run
```

### Configuration

| Variable | Default | |
|---|---|---|
| `VISITOR_SALT` | `change-me` | mixed into visitor hashes, so set it to a random value |
| `API_KEY` | empty | when set, protects create and delete |
| `RATE_LIMIT_PER_MINUTE` | `30` | links created per client per minute |
| `TRUST_PROXY` | `false` | set to `true` only behind nginx, Caddy or a load balancer |
| `DATABASE_PATH` | `instance/links.sqlite`, or `/data/links.sqlite` in Docker | |

### Deploying

The image runs anywhere that runs containers, such as a small VPS with Docker, Fly.io,
Railway, Render, or AWS ECS / Google Cloud Run with a persistent volume. Put it behind a
TLS-terminating proxy and set `TRUST_PROXY=true`, and short URLs will use your public
domain and `https`.

## CI

`.github/workflows/ci.yml` runs on every push and pull request:

1. **test**: pytest on Python 3.11, 3.12 and 3.13
2. **docker**: builds the image, starts a container, waits for `/healthz`, creates a link
   through the API and checks that it redirects

## Tests

```bash
pytest
```

35 tests cover:

- URL validation, including SSRF-style targets (`127.0.0.1`, `10.x`, `[::1]`, `169.254.169.254`),
  `javascript:` URLs, credentials and over-long URLs
- alias rules and reserved words
- create, redirect, 404, expiry (410) and disable
- API key enforcement
- click stats: unique visitors, bot exclusion, referrer and device breakdown
- that raw IPs never reach the database
- spoofed `X-Forwarded-For` being ignored unless a proxy is trusted
- rate limiting and refill timing, with an injectable clock
- the web form and stats page

## Possible improvements

- PostgreSQL + Redis to run several replicas behind a load balancer
- QR code for each short link
- Per-user accounts and link ownership
- Asynchronous click logging (queue) so redirects never wait on a database write
- Country-level stats via GeoIP

## License

MIT
