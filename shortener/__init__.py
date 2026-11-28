import os

from flask import Flask, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db
from .ratelimit import RateLimiter
from .routes import api, web


def _env_bool(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("DATABASE_PATH") or os.path.join(app.instance_path, "links.sqlite"),
        API_KEY=os.environ.get("API_KEY", ""),
        VISITOR_SALT=os.environ.get("VISITOR_SALT") or "change-me",
        RATE_LIMIT_PER_MINUTE=int(os.environ.get("RATE_LIMIT_PER_MINUTE") or 30),
        TRUST_PROXY=_env_bool("TRUST_PROXY"),
    )
    if test_config:
        app.config.update(test_config)
    if app.config["TRUST_PROXY"]:
        # take client IP, scheme and host from the one proxy in front of us (nginx, Caddy, a load balancer)
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    if os.path.dirname(app.config["DATABASE"]):
        os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)

    app.extensions["rate_limiter"] = RateLimiter(app.config["RATE_LIMIT_PER_MINUTE"])
    db.init_app(app)
    app.register_blueprint(api)
    app.register_blueprint(web)

    with app.app_context():
        db.init_db()

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", message="Page not found"), 404

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        return resp

    return app
