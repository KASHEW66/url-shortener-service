"""Creating and resolving short links."""
import ipaddress
import re
import secrets
import sqlite3
import string
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

ALPHABET = string.ascii_letters + string.digits
CODE_LENGTH = 7
ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$")
MAX_URL_LENGTH = 2048
# paths the app itself uses, so an alias can't shadow them
RESERVED = {"api", "static", "healthz", "stats", "admin", "login", "favicon.ico", "robots.txt"}


class LinkError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now_utc():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_url(url, own_host=None):
    if not isinstance(url, str) or not url.strip():
        raise LinkError("url is required")
    url = url.strip()
    if len(url) > MAX_URL_LENGTH:
        raise LinkError(f"url is longer than {MAX_URL_LENGTH} characters")
    if any(c.isspace() for c in url):
        raise LinkError("url must not contain spaces")

    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        raise LinkError("only http and https links can be shortened")
    host = (parts.hostname or "").lower()
    if not host:
        raise LinkError("url has no host")
    if parts.username or parts.password:
        raise LinkError("urls with embedded credentials are not allowed")

    # don't hand out redirects into private networks
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        raise LinkError("links to local addresses are not allowed")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            raise LinkError("url host must be a full domain name")
    else:
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified:
            raise LinkError("links to private or reserved IP addresses are not allowed")

    if own_host and host == own_host.split(":")[0].lower():
        raise LinkError("that is already a short link")
    return url


def validate_alias(alias):
    if not isinstance(alias, str) or not ALIAS_RE.match(alias):
        raise LinkError("alias must be 3-32 characters: letters, digits, - or _, starting with a letter or digit")
    if alias.lower() in RESERVED:
        raise LinkError("that alias is reserved")
    return alias


def random_code(length=CODE_LENGTH):
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def create(db, url, alias=None, expires_in_days=None, own_host=None):
    url = validate_url(url, own_host)
    expires_at = None
    if expires_in_days is not None:
        if isinstance(expires_in_days, bool) or not isinstance(expires_in_days, int) \
                or not 1 <= expires_in_days <= 3650:
            raise LinkError("expires_in_days must be a whole number between 1 and 3650")
        expires_at = iso(now_utc() + timedelta(days=expires_in_days))

    if alias:
        code = validate_alias(alias)
        try:
            db.execute("INSERT INTO links (code, target_url, expires_at, custom) VALUES (?, ?, ?, 1)",
                       (code, url, expires_at))
        except sqlite3.IntegrityError:
            raise LinkError("that alias is already taken", 409)
    else:
        # 62^7 codes, so a collision is very unlikely, but retry instead of assuming
        for _ in range(5):
            code = random_code()
            try:
                db.execute("INSERT INTO links (code, target_url, expires_at) VALUES (?, ?, ?)",
                           (code, url, expires_at))
                break
            except sqlite3.IntegrityError:
                continue
        else:
            raise LinkError("could not allocate a short code, try again", 503)
    db.commit()
    return get(db, code)


def get(db, code):
    return db.execute("SELECT * FROM links WHERE code = ?", (code,)).fetchone()


def resolve(db, code):
    """Return the link row if it can be followed, otherwise raise LinkError with 404 or 410."""
    link = get(db, code)
    if link is None:
        raise LinkError("short link not found", 404)
    if link["disabled"]:
        raise LinkError("this link has been disabled", 410)
    if link["expires_at"] and link["expires_at"] <= iso(now_utc()):
        raise LinkError("this link has expired", 410)
    return link


def disable(db, code):
    cur = db.execute("UPDATE links SET disabled = 1 WHERE code = ?", (code,))
    db.commit()
    if cur.rowcount == 0:
        raise LinkError("short link not found", 404)
