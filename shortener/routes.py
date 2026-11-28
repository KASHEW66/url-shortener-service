import hmac
import math

from flask import (Blueprint, abort, current_app, jsonify, redirect, render_template, request,
                   url_for)

from . import analytics, links
from .db import get_db
from .links import LinkError

api = Blueprint("api", __name__, url_prefix="/api")
web = Blueprint("web", __name__)


def client_ip():
    # with TRUST_PROXY on, ProxyFix has already put the real client address here
    return request.remote_addr or "unknown"


def check_rate_limit():
    ok, retry_after = current_app.extensions["rate_limiter"].allow(client_ip())
    if not ok:
        resp = jsonify(error="too many requests, slow down")
        resp.status_code = 429
        resp.headers["Retry-After"] = str(math.ceil(retry_after))
        abort(resp)


def require_api_key():
    expected = current_app.config["API_KEY"]
    if not expected:
        return
    sent = request.headers.get("X-API-Key", "")
    if not hmac.compare_digest(sent, expected):
        # abort(response) sends the response as-is, so the status has to be set on it
        resp = jsonify(error="missing or invalid API key")
        resp.status_code = 401
        abort(resp)


def link_json(link):
    return {
        "code": link["code"],
        "short_url": url_for("web.follow", code=link["code"], _external=True),
        "target_url": link["target_url"],
        "created_at": link["created_at"],
        "expires_at": link["expires_at"],
        "disabled": bool(link["disabled"]),
    }


@api.errorhandler(LinkError)
def api_link_error(err):
    return jsonify(error=str(err)), err.status


@api.post("/links")
def create_link():
    require_api_key()
    check_rate_limit()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise LinkError("request body must be a JSON object")
    link = links.create(
        get_db(),
        body.get("url"),
        alias=body.get("alias") or None,
        expires_in_days=body.get("expires_in_days"),
        own_host=request.host,
    )
    return link_json(link), 201


@api.get("/links/<code>")
def link_details(code):
    link = links.get(get_db(), code)
    if link is None:
        raise LinkError("short link not found", 404)
    days = request.args.get("days", "30")
    if not days.isdigit() or not 1 <= int(days) <= 365:
        raise LinkError("days must be between 1 and 365")
    return {**link_json(link), "stats": analytics.stats(get_db(), link["id"], int(days))}


@api.delete("/links/<code>")
def disable_link(code):
    require_api_key()
    links.disable(get_db(), code)
    return "", 204


@web.get("/healthz")
def healthz():
    get_db().execute("SELECT 1")
    return {"status": "ok"}


@web.route("/", methods=["GET", "POST"])
def index():
    created, error, form = None, None, {}
    if request.method == "POST":
        form = request.form
        if current_app.config["API_KEY"]:
            error = "Creating links from this page is turned off. Use the API with an API key."
        else:
            ok, _ = current_app.extensions["rate_limiter"].allow(client_ip())
            if not ok:
                error = "Too many links created from your address. Try again in a minute."
            else:
                try:
                    days = form.get("expires_in_days", "").strip()
                    created = link_json(links.create(
                        get_db(), form.get("url", ""), alias=form.get("alias", "").strip() or None,
                        expires_in_days=int(days) if days.isdigit() else None, own_host=request.host))
                except LinkError as e:
                    error = str(e)
    return render_template("index.html", created=created, error=error, form=form)


@web.get("/stats/<code>")
def stats_page(code):
    link = links.get(get_db(), code)
    if link is None:
        abort(404)
    s = analytics.stats(get_db(), link["id"])
    peak = max((d["clicks"] for d in s["clicks_by_day"]), default=0)
    return render_template("stats.html", link=link_json(link), s=s, peak=peak)


@web.get("/<code>")
def follow(code):
    db = get_db()
    try:
        link = links.resolve(db, code)
    except LinkError as e:
        return render_template("error.html", message=str(e)), e.status
    analytics.record_click(db, link["id"], client_ip(), request.headers.get("User-Agent", ""),
                           request.headers.get("Referer", ""), current_app.config["VISITOR_SALT"])
    # 302 rather than 301 so browsers don't cache it and every click is counted
    resp = redirect(link["target_url"], code=302)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "unsafe-url"
    return resp
