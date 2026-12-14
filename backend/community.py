"""Community API shared access, validation, and notification helpers."""
import hashlib
import io
import json
import os
import secrets
import smtplib
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from functools import wraps

from flask import Blueprint, abort, current_app, g, request, session
from PIL import Image
from werkzeug.exceptions import HTTPException

from db import commit, connect, query

api = Blueprint("community", __name__, url_prefix="/api/community")
MAX_IMAGE = 2 * 1024 * 1024


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def unpack(value):
    return json.loads(value) if value else {}


def data():
    payload = request.get_json()
    if not isinstance(payload, dict):
        abort(400, "Expected a JSON object.")
    return payload


def field(payload, key, limit, required=False):
    value = payload.get(key, "")
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        abort(400, f"Enter a valid {key.replace('_', ' ')} (up to {limit} characters).")
    return value.strip()


def integer(value, minimum=1, maximum=2147483647):
    try:
        if isinstance(value, (bool, float)):
            raise ValueError
        number = int(value)
        if minimum <= number <= maximum:
            return number
    except (ValueError, TypeError, OverflowError):
        pass
    abort(400, f"Enter a whole number between {minimum} and {maximum}.")


def flag(payload, key, default=False):
    value = payload.get(key, default)
    if not isinstance(value, bool):
        abort(400, f"Invalid {key.replace('_', ' ')}.")
    return value


def page():
    return (integer(request.args.get("page", "1"), maximum=10000) - 1) * 30


def current_user():
    if "community_user" not in g:
        g.community_user = None
        if session.get("uid"):
            g.community_user = query(
                "SELECT * FROM users WHERE id=%s AND session_version=%s AND NOT suspended",
                (session["uid"], session.get("version")), one=True,
            )
            if not g.community_user:
                session.clear()
    return g.community_user


def csrf():
    token = session.get("csrf", "")
    if not token or not secrets.compare_digest(token, request.headers.get("X-CSRF-Token", "")):
        abort(403, "Refresh the page and try again.")


def require(level="member"):
    def decorate(fn):
        @wraps(fn)
        def guarded(*args, **kwargs):
            user = current_user()
            if not user:
                abort(401, "Sign in to continue.")
            if level != "account" and not user["verified"]:
                abort(403, "Verify your email to continue.")
            if level == "staff" and user["role"] not in ("admin", "moderator"):
                abort(403, "Staff access required.")
            if level == "admin" and user["role"] != "admin":
                abort(403, "Administrator access required.")
            return fn(user, *args, **kwargs)
        return guarded
    return decorate


def limit(scope, attempts, seconds=900, identity=""):
    bucket = hashlib.sha256(f"{scope}:{request.remote_addr}:{identity}".encode()).hexdigest()
    window = int(time.time()) // seconds
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO rate_limits VALUES (%s,%s,1,%s) "
            "ON DUPLICATE KEY UPDATE attempts=attempts+1", (bucket, window, (window + 1) * seconds),
        )
        cursor.execute("SELECT attempts FROM rate_limits WHERE bucket=%s AND window_id=%s", (bucket, window))
        count = cursor.fetchone()[0]
        connection.commit()
    if count > attempts:
        abort(429, "Too many attempts. Try again later.")


def send_mail(email, subject, message):
    if not os.getenv("SMTP_HOST") or not os.getenv("SMTP_FROM"):
        return False
    try:
        mail = EmailMessage()
        mail["From"] = os.environ["SMTP_FROM"]
        mail["To"] = email
        mail["Subject"] = subject
        mail.set_content(message)
        secure = os.getenv("SMTP_SSL") == "1"
        smtp_class = smtplib.SMTP_SSL if secure else smtplib.SMTP
        import ssl
        context = ssl.create_default_context()
        options = {"context": context} if secure else {}
        with smtp_class(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "465" if secure else "587")),
                        timeout=5, **options) as smtp:
            if not secure:
                smtp.starttls(context=context)
            if os.getenv("SMTP_USER"):
                smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(mail)
        return True
    except (OSError, ValueError, KeyError, smtplib.SMTPException):
        current_app.logger.warning("SMTP delivery failed.")
        return False


def notify(user_id, kind, message):
    user = query("SELECT email, profile, verified FROM users WHERE id=%s AND NOT suspended", (user_id,), one=True)
    if not user:
        return
    profile = unpack(user["profile"])
    if kind != "announcement" and kind in profile.get("muted", []):
        return
    query("INSERT INTO notifications (user_id,kind,message) VALUES (%s,%s,%s)",
          (user_id, kind, message), write=True)
    if user["verified"] and profile.get("email_notifications"):
        g.outbox = getattr(g, "outbox", [])
        g.outbox.append((user["email"], "TouchGrass Ohio", "You have a new notification. Sign in to view it."))


def blocked(first, second):
    if not first or not second:
        return False
    return query("SELECT 1 FROM blocks WHERE (owner_id=%s AND target_id=%s) OR "
                 "(owner_id=%s AND target_id=%s)", (first, second, second, first), one=True) is not None


def friendship(first, second):
    if not first or not second or first == second:
        return None
    return query("SELECT * FROM connections WHERE low_id=%s AND high_id=%s",
                 tuple(sorted((first, second))), one=True)


def friends(user_id):
    return query(
        """SELECT u.id,u.username,u.profile,(u.avatar IS NOT NULL) AS has_avatar
           FROM connections c JOIN users u ON u.id=IF(c.low_id=%s,c.high_id,c.low_id)
           WHERE (c.low_id=%s OR c.high_id=%s) AND c.accepted AND NOT u.suspended""",
        (user_id, user_id, user_id),
    )


def image_upload():
    file = request.files.get("image")
    if file is None:
        abort(400, "Choose an image.")
    content = file.stream.read(MAX_IMAGE + 1)
    if len(content) > MAX_IMAGE:
        abort(413, "Images must be 2 MB or smaller.")
    try:
        with Image.open(io.BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as img:
            if img.width * img.height > 12_000_000:
                abort(400, "Image dimensions are too large.")
            img.thumbnail((1200, 1200))
            output = io.BytesIO()
            img.convert("RGB").save(output, "JPEG", quality=85)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        abort(400, "Use a valid JPEG, PNG or WebP image.")


def audit(actor, action, target=None):
    query("INSERT INTO admin_audit (actor,action,target) VALUES (%s,%s,%s)",
          (actor, action, target), write=True)


@api.before_request
def protect_mutations():
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        csrf()
        limit("write", 160, 60)


@api.after_request
def finish(response):
    if response.status_code < 400:
        commit()
        for mail in getattr(g, "outbox", []):
            send_mail(*mail)
    response.headers["Cache-Control"] = "no-store"
    return response


@api.errorhandler(HTTPException)
def api_error(error):
    return {"error": error.description}, error.code
