import hashlib
import re
from urllib.parse import urlsplit

BOT_RE = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|curl|wget|python-requests|headless",
                    re.IGNORECASE)
MOBILE_RE = re.compile(r"Mobile|Android|iPhone|iPod|Opera Mini|IEMobile", re.IGNORECASE)
TABLET_RE = re.compile(r"iPad|Tablet", re.IGNORECASE)


def device_type(user_agent):
    ua = user_agent or ""
    if not ua or BOT_RE.search(ua):
        return "bot"
    if TABLET_RE.search(ua):
        return "tablet"
    if MOBILE_RE.search(ua):
        return "mobile"
    return "desktop"


def referrer_domain(referrer):
    if not referrer:
        return ""
    host = (urlsplit(referrer).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def visitor_id(ip, salt):
    """One-way hash so unique visitors can be counted without storing IP addresses."""
    return hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()[:16]


def record_click(db, link_id, ip, user_agent, referrer, salt):
    db.execute(
        "INSERT INTO clicks (link_id, visitor, referrer, device) VALUES (?, ?, ?, ?)",
        (link_id, visitor_id(ip, salt), referrer_domain(referrer), device_type(user_agent)),
    )
    db.commit()


def stats(db, link_id, days=30):
    # bots are kept in the table but left out of the numbers people look at
    human = "link_id = ? AND device != 'bot'"
    total, unique = db.execute(
        f"SELECT COUNT(*), COUNT(DISTINCT visitor) FROM clicks WHERE {human}", (link_id,)
    ).fetchone()
    bots = db.execute("SELECT COUNT(*) FROM clicks WHERE link_id = ? AND device = 'bot'",
                      (link_id,)).fetchone()[0]
    by_day = db.execute(
        f"""
        SELECT substr(clicked_at, 1, 10) AS day, COUNT(*) AS clicks
        FROM clicks WHERE {human} AND clicked_at >= strftime('%Y-%m-%d', 'now', ?)
        GROUP BY day ORDER BY day
        """,
        (link_id, f"-{int(days)} days"),
    ).fetchall()
    referrers = db.execute(
        f"""
        SELECT CASE WHEN referrer = '' THEN '(direct)' ELSE referrer END AS source, COUNT(*) AS clicks
        FROM clicks WHERE {human} GROUP BY source ORDER BY clicks DESC LIMIT 10
        """,
        (link_id,),
    ).fetchall()
    devices = db.execute(
        f"SELECT device, COUNT(*) AS clicks FROM clicks WHERE {human} GROUP BY device ORDER BY clicks DESC",
        (link_id,),
    ).fetchall()
    last = db.execute("SELECT MAX(clicked_at) FROM clicks WHERE link_id = ?", (link_id,)).fetchone()[0]
    return {
        "total_clicks": total,
        "unique_visitors": unique,
        "bot_clicks": bots,
        "last_click_at": last,
        "clicks_by_day": [dict(r) for r in by_day],
        "top_referrers": [dict(r) for r in referrers],
        "devices": {r["device"]: r["clicks"] for r in devices},
    }
