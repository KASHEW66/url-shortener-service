from datetime import datetime, timedelta, timezone

from shortener.analytics import device_type, referrer_domain
from shortener.db import get_db
from shortener.ratelimit import RateLimiter

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"


def test_create_and_follow(client, make_link):
    link = make_link("https://example.com/landing?utm=1")
    assert len(link["code"]) == 7
    assert link["short_url"] == f"http://sh.rt/{link['code']}"

    resp = client.get(f"/{link['code']}")
    assert resp.status_code == 302
    assert resp.headers["Location"] == "https://example.com/landing?utm=1"
    assert resp.headers["Cache-Control"] == "no-store"


def test_custom_alias_and_conflict(client, make_link):
    make_link(alias="launch")
    again = client.post("/api/links", json={"url": "https://example.org", "alias": "launch"})
    assert again.status_code == 409
    assert client.get("/launch").status_code == 302


def test_validation_errors_are_json(client):
    resp = client.post("/api/links", json={"url": "http://127.0.0.1/"})
    assert resp.status_code == 400
    assert "private" in resp.get_json()["error"]
    assert client.post("/api/links", data="nope").status_code == 400
    bad_expiry = client.post("/api/links", json={"url": "https://example.com", "expires_in_days": "7"})
    assert bad_expiry.status_code == 400


def test_unknown_code_404(client):
    resp = client.get("/doesnotexist")
    assert resp.status_code == 404
    assert b"not found" in resp.data


def test_expired_link_410(app, client, make_link):
    link = make_link(expires_in_days=1)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with app.app_context():
        db = get_db()
        db.execute("UPDATE links SET expires_at = ? WHERE code = ?", (past, link["code"]))
        db.commit()
    resp = client.get(f"/{link['code']}")
    assert resp.status_code == 410
    assert b"expired" in resp.data


def test_disable_link(client, make_link):
    link = make_link()
    assert client.delete(f"/api/links/{link['code']}").status_code == 204
    assert client.get(f"/{link['code']}").status_code == 410
    assert client.delete("/api/links/nothere").status_code == 404


def test_api_key_required_when_configured(app, client):
    app.config["API_KEY"] = "s3cret"
    assert client.post("/api/links", json={"url": "https://example.com"}).status_code == 401
    ok = client.post("/api/links", json={"url": "https://example.com"}, headers={"X-API-Key": "s3cret"})
    assert ok.status_code == 201
    assert client.delete(f"/api/links/{ok.get_json()['code']}").status_code == 401


def test_click_stats(client, make_link):
    code = make_link()["code"]
    visits = [
        ("1.1.1.1", CHROME, "https://www.google.com/search?q=x"),
        ("1.1.1.1", CHROME, "https://www.google.com/"),
        ("2.2.2.2", IPHONE, "https://t.co/abc"),
        ("3.3.3.3", IPHONE, ""),
        ("4.4.4.4", "Googlebot/2.1 (+http://www.google.com/bot.html)", ""),
    ]
    for ip, ua, ref in visits:
        client.get(f"/{code}", headers={"User-Agent": ua, "Referer": ref}, environ_base={"REMOTE_ADDR": ip})

    stats = client.get(f"/api/links/{code}").get_json()["stats"]
    assert stats["total_clicks"] == 4
    assert stats["unique_visitors"] == 3
    assert stats["bot_clicks"] == 1
    assert stats["devices"] == {"mobile": 2, "desktop": 2}
    refs = {r["source"]: r["clicks"] for r in stats["top_referrers"]}
    assert refs == {"google.com": 2, "t.co": 1, "(direct)": 1}
    assert stats["clicks_by_day"][0]["clicks"] == 4


def test_ip_addresses_are_not_stored(app, client, make_link):
    code = make_link()["code"]
    client.get(f"/{code}", environ_base={"REMOTE_ADDR": "203.0.113.50"})
    with app.app_context():
        rows = get_db().execute("SELECT * FROM clicks").fetchall()
    assert all("203.0.113.50" not in str(tuple(r)) for r in rows)


def test_forwarded_for_ignored_unless_trusted(client, make_link):
    code = make_link()["code"]
    for fake in ["9.9.9.1", "9.9.9.2", "9.9.9.3"]:
        client.get(f"/{code}", headers={"X-Forwarded-For": fake, "User-Agent": CHROME})
    assert client.get(f"/api/links/{code}").get_json()["stats"]["unique_visitors"] == 1


def test_behind_trusted_proxy(tmp_path):
    from shortener import create_app
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "p.sqlite"), "TRUST_PROXY": True})
    client = app.test_client()
    proxy = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "sh.rt"}
    link = client.post("/api/links", json={"url": "https://example.com"}, headers=proxy).get_json()
    assert link["short_url"].startswith("https://sh.rt/")
    for ip in ["9.9.9.1", "9.9.9.2", "9.9.9.1"]:
        client.get(f"/{link['code']}", headers={**proxy, "X-Forwarded-For": ip, "User-Agent": CHROME})
    assert client.get(f"/api/links/{link['code']}").get_json()["stats"]["unique_visitors"] == 2


def test_rate_limit(app, client):
    app.extensions["rate_limiter"] = RateLimiter(3)
    codes = [client.post("/api/links", json={"url": "https://example.com"}).status_code for _ in range(5)]
    assert codes == [201, 201, 201, 429, 429]
    resp = client.post("/api/links", json={"url": "https://example.com"})
    assert int(resp.headers["Retry-After"]) >= 1


def test_rate_limiter_refills():
    t = [0.0]
    limiter = RateLimiter(60, burst=2, clock=lambda: t[0])
    assert limiter.allow("a")[0] and limiter.allow("a")[0]
    assert not limiter.allow("a")[0]
    assert limiter.allow("b")[0]          # separate bucket per client
    t[0] += 1.0                           # 60/min = one token per second
    assert limiter.allow("a")[0]


def test_web_form_and_stats_page(client):
    resp = client.post("/", data={"url": "https://example.com/from-form", "alias": "", "expires_in_days": ""})
    html = resp.get_data(as_text=True)
    assert "Your short link" in html
    code = html.split('href="http://sh.rt/')[1].split('"')[0]
    client.get(f"/{code}")
    page = client.get(f"/stats/{code}").get_data(as_text=True)
    assert "unique visitors" in page and "example.com/from-form" in page

    err = client.post("/", data={"url": "http://localhost/"}).get_data(as_text=True)
    assert "local addresses" in err


def test_healthz_and_headers(client):
    resp = client.get("/healthz")
    assert resp.get_json() == {"status": "ok"}
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_helpers():
    assert device_type("") == "bot"
    assert device_type("curl/8.4.0") == "bot"
    assert device_type("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)") == "tablet"
    assert referrer_domain("https://www.linkedin.com/feed/") == "linkedin.com"
    assert referrer_domain("") == ""
