"""Account lifecycle, profile privacy and mutual friendships."""
import hashlib
import json
import math
import os
import re
import secrets
from datetime import timedelta

from flask import Response, abort, g, request, session
from mysql.connector import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from community import (api, audit, blocked, commit, current_user, data, field, flag, friends,
                       friendship, image_upload, integer, limit, notify, page, query,
                       require, send_mail, unpack, utcnow)

PROFILE_FIELDS = {
    "display_name": 80, "sex": 60, "occupation": 100, "bio": 600, "location": 100,
    "experience": 40, "activities": 150, "difficulty": 50, "preferred_park": 150,
}
NOTIFICATION_KINDS = {
    "friend_request", "friend_accepted", "friends_hike", "invite", "join_request",
    "participation", "comment", "like", "reminder", "event_change", "warning",
}
DUMMY_HASH = generate_password_hash(secrets.token_hex(32))


EMAIL_PATTERN = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def email_address(payload):
    email = field(payload, "email", 254, True).lower()
    if not EMAIL_PATTERN.fullmatch(email):
        abort(400, "Enter a valid email address.")
    return email


def password_value(payload, key="password"):
    value = payload.get(key)
    if not isinstance(value, str) or not 12 <= len(value) <= 128:
        abort(400, "Use a password with 12 to 128 characters.")
    return value


def establish(user):
    session.clear()
    session.update(uid=user["id"], version=user["session_version"], csrf=secrets.token_urlsafe(32))
    session.permanent = True
    query("UPDATE users SET last_seen=%s WHERE id=%s", (utcnow(), user["id"]), write=True)


def issue_token(user, purpose):
    query("SELECT id FROM users WHERE id=%s FOR UPDATE", (user["id"],), one=True)
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    expiry = utcnow() + (timedelta(hours=24) if purpose == "verify" else timedelta(minutes=45))
    query("DELETE FROM account_tokens WHERE user_id=%s AND purpose=%s", (user["id"], purpose), write=True)
    query("INSERT INTO account_tokens VALUES (%s,%s,%s,%s)",
          (digest, user["id"], purpose, expiry), write=True)
    commit()
    base = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    return send_mail(user["email"], "TouchGrass Ohio account",
                     f"Open this link to continue:\n{base}/community/account#{purpose}:{raw}")


@api.get("/session")
def session_info():
    session.setdefault("csrf", secrets.token_urlsafe(32))
    user = current_user()
    session.setdefault("csrf", secrets.token_urlsafe(32))
    if not user:
        return {"csrf": session["csrf"], "user": None}
    if not user["last_seen"] or utcnow() - user["last_seen"] > timedelta(minutes=15):
        query("UPDATE users SET last_seen=%s WHERE id=%s", (utcnow(), user["id"]), write=True)
    return {"csrf": session["csrf"], "user": {
        **profile_view(user, user["id"]), "email": user["email"],
        "verified": bool(user["verified"]), "role": user["role"],
        "unread": query("SELECT COUNT(*) AS n FROM notifications WHERE user_id=%s AND NOT seen",
                        (user["id"],), one=True)["n"],
    }}


@api.post("/register")
def register():
    limit("register", 6)
    payload = data()
    email = email_address(payload)
    name = field(payload, "username", 32, True).lower()
    if not re.fullmatch(r"[a-z0-9_]{3,32}", name):
        abort(400, "Use 3–32 letters, numbers or underscores in your username.")
    try:
        uid = query("INSERT INTO users (email,username,password_hash,profile) VALUES (%s,%s,%s,%s)",
                    (email, name, generate_password_hash(password_value(payload)), "{}"), write=True)
    except IntegrityError:
        abort(409, "The email or username is already registered.")
    establish({"id": uid, "session_version": 0})
    sent = issue_token({"id": uid, "email": email}, "verify")
    return {"message": "Check your email to verify your account." if sent else
            "Account created. Email delivery is unavailable. Contact the site administrator."}, 201


@api.post("/login")
def login():
    payload = data()
    identity = field(payload, "identity", 254, True).lower()
    limit("login-ip", 30)
    limit("login-account", 8, identity=identity)
    password = payload.get("password")
    if not isinstance(password, str) or len(password) > 128:
        abort(400, "Enter your password.")
    user = query("SELECT * FROM users WHERE email=%s OR username=%s", (identity, identity), one=True)
    if not check_password_hash(user["password_hash"] if user else DUMMY_HASH, password) or not user or user["suspended"]:
        abort(401, "Invalid credentials or unavailable account.")
    if flag(payload, "admin") and (not user["verified"] or user["role"] not in ("admin", "moderator")):
        abort(403, "Staff access required.")
    establish(user)
    return {"message": "Signed in."}


@api.post("/logout")
def logout():
    session.clear()
    return {"message": "Signed out."}


@api.post("/forgot")
def forgot():
    limit("forgot", 6)
    user = query("SELECT * FROM users WHERE email=%s AND NOT suspended", (email_address(data()),), one=True)
    if user:
        issue_token(user, "reset")
    return {"message": "If this address is registered and email is available, look for a reset link."}


@api.post("/resend")
@require("account")
def resend(user):
    limit("resend", 4, identity=user["id"])
    if user["verified"]:
        return {"message": "Your email is already verified."}
    sent = issue_token(user, "verify")
    return {"message": "Verification email sent." if sent else "Email delivery is unavailable."}


@api.post("/token/<purpose>")
def redeem(purpose):
    if purpose not in ("verify", "reset"):
        abort(404)
    limit("redeem", 12)
    payload = data()
    digest = hashlib.sha256(field(payload, "token", 100, True).encode()).hexdigest()
    # Lock the account before the token so issuance and redemption use the same lock order.
    token = query("SELECT user_id FROM account_tokens WHERE digest=%s AND purpose=%s",
                  (digest, purpose), one=True)
    if not token:
        abort(400, "This link is invalid or expired.")
    uid = token["user_id"]
    user = query("SELECT suspended FROM users WHERE id=%s FOR UPDATE", (uid,), one=True)
    token = query("SELECT expires_at FROM account_tokens WHERE digest=%s AND purpose=%s FOR UPDATE",
                  (digest, purpose), one=True)
    if not user or user["suspended"] or not token or token["expires_at"] <= utcnow():
        abort(400, "This link is invalid or expired.")
    if purpose == "reset":
        query("UPDATE users SET password_hash=%s,session_version=session_version+1 WHERE id=%s",
              (generate_password_hash(password_value(payload)), uid), write=True)
    else:
        query("UPDATE users SET verified=TRUE WHERE id=%s", (uid,), write=True)
    query("DELETE FROM account_tokens WHERE digest=%s", (digest,), write=True)
    return {"message": "Password updated. Sign in again." if purpose == "reset" else "Email verified."}


def profile_view(user, viewer):
    p = unpack(user["profile"])
    if viewer != user["id"]:
        permitted = set(p.get("visible_fields", []))
        p = {key: p[key] for key in p.keys() & permitted & (set(PROFILE_FIELDS) | {"age"})}
    return {
        "id": user["id"], "username": user["username"], "profile": p,
        "joined": user.get("created_at"),
        "avatar": bool(user.get("avatar") or user.get("has_avatar")),
    }


def visible_profile(uid, viewer):
    user = query("SELECT * FROM users WHERE id=%s AND NOT suspended", (uid,), one=True)
    if not user or blocked(uid, viewer):
        abort(404, "Profile unavailable.")
    if uid != viewer:
        visibility = unpack(user["profile"]).get("visibility", "public")
        connection = friendship(uid, viewer)
        if visibility == "private" or (visibility == "friends" and not (connection and connection["accepted"])):
            abort(404, "Profile unavailable.")
    return user


@api.get("/profiles/<int:uid>")
@require()
def profile(user, uid):
    target = visible_profile(uid, user["id"])
    result = profile_view(target, user["id"])
    result["friend_count"] = len(friends(uid))
    prefs = unpack(target["profile"])
    if uid == user["id"] or prefs.get("share_favorites"):
        result["favorites"] = query(
            """SELECT t.trail_id,t.trail_name FROM favorites f JOIN Trails t USING(trail_id)
               LEFT JOIN trail_settings s USING(trail_id)
               WHERE f.user_id=%s AND NOT COALESCE(s.archived,FALSE) ORDER BY f.created_at DESC LIMIT 30""", (uid,),
        )
    from hikes import can_view
    events = query("SELECT e.*,u.suspended FROM hiking_events e JOIN users u ON u.id=e.owner_id "
                   "WHERE (e.owner_id=%s OR EXISTS "
                   "(SELECT 1 FROM event_members m WHERE m.event_id=e.id AND m.user_id=%s AND m.status='accepted')) "
                   "AND e.state NOT IN ('removed','cancelled') ORDER BY e.starts_at DESC LIMIT 100", (uid, uid))
    result["hikes"] = [{**{k: event[k] for k in ("id", "title", "state")},
                        "starts_at": event["starts_at"].isoformat() + "Z"}
                       for event in events if can_view(event, user["id"])]
    return result


@api.put("/profile")
@require("account")
def save_profile(user):
    payload = data()
    values = {key: field(payload, key, length) for key, length in PROFILE_FIELDS.items()}
    values["age"] = integer(payload["age"], 13, 120) if payload.get("age") not in ("", None) else None
    raw_miles = payload.get("miles")
    if raw_miles not in (None, ""):
        try:
            miles = float(raw_miles)
        except (ValueError, TypeError):
            abort(400, "Enter a valid preferred distance.")
        if not math.isfinite(miles) or not 0.1 <= miles <= 500:
            abort(400, "Preferred distance must be 0.1–500 miles.")
        values["miles"] = miles
    visibility = payload.get("visibility", "public")
    if visibility not in ("public", "friends", "private"):
        abort(400, "Choose valid profile visibility.")
    values["visibility"] = visibility
    for key, default in (("discoverable", True), ("share_favorites", False),
                         ("email_notifications", False), ("track_views", True)):
        values[key] = flag(payload, key, default)
    for key, allowed in (("visible_fields", set(PROFILE_FIELDS) | {"age"}), ("muted", NOTIFICATION_KINDS)):
        items = payload.get(key, [])
        if not isinstance(items, list) or not all(isinstance(x, str) and x in allowed for x in items):
            abort(400, f"Invalid {key.replace('_', ' ')}.")
        values[key] = sorted(set(items))
    query("UPDATE users SET profile=%s WHERE id=%s", (json.dumps(values), user["id"]), write=True)
    if not values["track_views"]:
        query("DELETE FROM trail_interactions WHERE user_id=%s", (user["id"],), write=True)
    return {"message": "Profile saved."}


@api.put("/account")
@require("account")
def edit_account(user):
    payload = data()
    user = query("SELECT * FROM users WHERE id=%s AND session_version=%s AND NOT suspended FOR UPDATE",
                 (user["id"], user["session_version"]), one=True)
    if not user:
        abort(401, "Sign in again to continue.")
    if not check_password_hash(user["password_hash"], password_value(payload, "current_password")):
        abort(403, "Current password is incorrect.")
    email = email_address(payload)
    changed = email != user["email"]
    if changed and user["role"] == "admin" and not query(
        "SELECT id FROM users WHERE role='admin' AND verified AND NOT suspended AND id<>%s LIMIT 1",
        (user["id"],), one=True,
    ):
        abort(409, "A second verified administrator is needed before changing this email address.")
    new_hash = generate_password_hash(password_value(payload)) if payload.get("password") else user["password_hash"]
    try:
        query("UPDATE users SET email=%s,verified=%s,password_hash=%s,session_version=session_version+1 WHERE id=%s",
              (email, user["verified"] and not changed, new_hash, user["id"]), write=True)
    except IntegrityError:
        abort(409, "Email is already in use.")
    query("DELETE FROM account_tokens WHERE user_id=%s", (user["id"],), write=True)
    user["session_version"] += 1
    establish(user)
    sent = issue_token({"id": user["id"], "email": email}, "verify") if changed else False
    return {"message": ("Check your new email to verify it." if sent else
                        "Email updated. Verification delivery is unavailable.") if changed else "Account updated."}


@api.delete("/account")
@require("account")
def delete_account(user):
    if user["role"] == "admin":
        abort(409, "Transfer administrator privileges before deleting this account.")
    if not check_password_hash(user["password_hash"], password_value(data(), "current_password")):
        abort(403, "Current password is incorrect.")
    query("DELETE FROM users WHERE id=%s", (user["id"],), write=True)
    session.clear()
    return {"message": "Account permanently deleted."}


@api.put("/avatar")
@require("account")
def save_avatar(user):
    query("UPDATE users SET avatar=%s WHERE id=%s", (image_upload(), user["id"]), write=True)
    return {"message": "Profile picture updated."}


@api.get("/avatar/<int:uid>")
@require("account")
def avatar(user, uid):
    target = visible_profile(uid, user["id"])
    if not target["avatar"]:
        abort(404)
    return Response(target["avatar"], mimetype="image/jpeg")


@api.get("/friends")
@require()
def friend_lists(user):
    uid = user["id"]
    rows = query(
        """SELECT u.id,u.username,u.profile,c.accepted,c.requester
           FROM connections c JOIN users u ON u.id=IF(c.low_id=%s,c.high_id,c.low_id)
           WHERE (c.low_id=%s OR c.high_id=%s) AND NOT u.suspended
           ORDER BY c.created_at DESC,u.id LIMIT 30 OFFSET %s""", (uid, uid, uid, page()),
    )
    groups = {"friends": [], "incoming": [], "sent": [], "blocked": []}
    for row in rows:
        key = "friends" if row["accepted"] else "sent" if row["requester"] == uid else "incoming"
        p = unpack(row["profile"])
        if p.get("visibility") == "private" or (p.get("visibility") == "friends" and key != "friends"):
            row = {**row, "profile": "{}"}
        groups[key].append(profile_view(row, uid))
    groups["blocked"] = query("SELECT u.id,u.username FROM blocks b JOIN users u ON u.id=b.target_id "
                              "WHERE b.owner_id=%s ORDER BY u.username LIMIT 30 OFFSET %s", (uid, page()))
    return groups


@api.get("/people")
@require()
def people(user):
    uid = user["id"]
    needle = request.args.get("q", "").strip().lower()[:80]
    own = unpack(user["profile"])
    rows = query(
        """SELECT u.id,u.username,u.profile,(u.avatar IS NOT NULL) AS has_avatar,
           (SELECT COUNT(*) FROM connections mine JOIN connections theirs
              ON IF(mine.low_id=%s,mine.high_id,mine.low_id)=IF(theirs.low_id=u.id,theirs.high_id,theirs.low_id)
              WHERE mine.accepted AND theirs.accepted AND (mine.low_id=%s OR mine.high_id=%s)
              AND (theirs.low_id=u.id OR theirs.high_id=u.id)) AS mutual,
           IF(COALESCE(JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.share_favorites')),'false')='true',
              (SELECT COUNT(*) FROM favorites own JOIN favorites candidate USING(trail_id)
               LEFT JOIN trail_settings ts USING(trail_id) WHERE own.user_id=%s
                 AND candidate.user_id=u.id AND NOT COALESCE(ts.archived,FALSE)),0) AS common_trails
           FROM users u WHERE u.id<>%s AND NOT u.suspended AND u.verified
           AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.visibility')),'public')='public'
           AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.discoverable')),'true')='true'
           AND NOT EXISTS (SELECT 1 FROM blocks b WHERE (b.owner_id=u.id AND b.target_id=%s)
               OR (b.target_id=u.id AND b.owner_id=%s))
           AND NOT EXISTS (SELECT 1 FROM connections c WHERE c.low_id=LEAST(u.id,%s)
               AND c.high_id=GREATEST(u.id,%s))
           AND (LOCATE(%s,LOWER(u.username))>0 OR LOCATE(%s,LOWER(COALESCE(
               JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.display_name')),'')))>0 AND
               JSON_CONTAINS(JSON_EXTRACT(u.profile,'$.visible_fields'), '"display_name"'))
           ORDER BY mutual+common_trails+IF(
             JSON_CONTAINS(JSON_EXTRACT(u.profile,'$.visible_fields'), '"activities"')
               AND LOWER(JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.activities')))=%s,1,0)+IF(
             JSON_CONTAINS(JSON_EXTRACT(u.profile,'$.visible_fields'), '"location"')
               AND LOWER(JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.location')))=%s,1,0) DESC,u.username
           LIMIT 30 OFFSET %s""",
        (uid, uid, uid, uid, uid, uid, uid, uid, uid, needle, needle,
         own.get("activities", "").lower() or None, own.get("location", "").lower() or None, page()),
    )
    return {"people": [profile_view(row, uid) for row in rows]}


@api.post("/friends/<int:target>/<action>")
@require()
def friend_action(user, target, action):
    uid = user["id"]
    if target == uid:
        abort(400, "Choose another person.")
    pair = tuple(sorted((uid, target)))
    locked = query("SELECT id,suspended FROM users WHERE id IN (%s,%s) ORDER BY id FOR UPDATE", pair)
    if len(locked) != 2:
        abort(404)
    relation = friendship(uid, target)
    if action == "unblock":
        query("DELETE FROM blocks WHERE owner_id=%s AND target_id=%s", (uid, target), write=True)
    elif action == "block":
        query("INSERT IGNORE INTO blocks VALUES (%s,%s)", (uid, target), write=True)
        query("DELETE FROM connections WHERE low_id=%s AND high_id=%s", pair, write=True)
    elif action == "request":
        candidate = visible_profile(target, uid)
        if relation or not candidate["verified"] or not unpack(candidate["profile"]).get("discoverable", True):
            abort(409, "Friend request unavailable.")
        query("INSERT INTO connections (low_id,high_id,requester) VALUES (%s,%s,%s)", (*pair, uid), write=True)
        notify(target, "friend_request", f"@{user['username']} sent a friend request.")
    elif relation and not blocked(uid, target):
        if action == "accept" and not relation["accepted"] and relation["requester"] != uid and not any(p["suspended"] for p in locked):
            query("UPDATE connections SET accepted=TRUE WHERE low_id=%s AND high_id=%s", pair, write=True)
            notify(target, "friend_accepted", f"@{user['username']} accepted your friend request.")
        elif (action == "remove" and relation["accepted"]) or (
            not relation["accepted"] and ((action == "cancel" and relation["requester"] == uid)
                                         or (action == "decline" and relation["requester"] != uid))
        ):
            query("DELETE FROM connections WHERE low_id=%s AND high_id=%s", pair, write=True)
        else:
            abort(409, "This action is unavailable.")
    else:
        abort(404, "Connection unavailable.")
    return {"message": "Connection updated."}
