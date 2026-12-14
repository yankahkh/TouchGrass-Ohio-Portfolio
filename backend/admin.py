"""Role-gated moderation and catalog management."""
import math
from urllib.parse import urlsplit

from flask import abort, request
from mysql.connector import IntegrityError

from community import api, audit, data, field, flag, integer, notify, page, query, require
from hikes import event_row, event_summary, visible_event


@api.get("/site")
def public_site():
    settings = query("SELECT name,value FROM community_settings WHERE name IN ('announcement','guidelines','site_title')")
    return {"settings": {row["name"]: row["value"] for row in settings}}


@api.post("/reports")
@require()
def report(user):
    payload = data()
    kind = field(payload, "kind", 10, True)
    target = integer(payload.get("target"))
    uid = user["id"]
    if kind == "event":
        visible_event(target, uid)
    elif kind == "comment":
        from community import blocked
        row = query("SELECT event_id,user_id FROM post_comments WHERE id=%s AND NOT hidden", (target,), one=True)
        if not row or blocked(uid, row["user_id"]):
            abort(404)
        visible_event(row["event_id"], uid)
    elif kind == "user":
        if target == uid or not query("SELECT id FROM users WHERE id=%s AND NOT suspended", (target,), one=True):
            abort(404)
    else:
        abort(400, "Choose a valid report type.")
    query("INSERT INTO reports (reporter,kind,target,reason) VALUES (%s,%s,%s,%s)",
          (uid, kind, target, field(payload, "reason", 1000, True)), write=True)
    return {"message": "Report submitted."}, 201


@api.get("/admin")
@require("staff")
def dashboard(user):
    stats = query(
        """SELECT (SELECT COUNT(*) FROM users) AS users,
           (SELECT COUNT(*) FROM users WHERE NOT suspended AND last_seen>=UTC_TIMESTAMP()-INTERVAL 30 DAY) AS active,
           (SELECT COUNT(*) FROM users WHERE created_at>=UTC_TIMESTAMP()-INTERVAL 7 DAY) AS new_users,
           (SELECT COUNT(*) FROM users WHERE suspended) AS suspended,
           (SELECT COUNT(*) FROM Trails t LEFT JOIN trail_settings s USING(trail_id)
            WHERE NOT COALESCE(s.archived,FALSE)) AS trails,
           (SELECT COUNT(*) FROM favorites) AS favorites,
           (SELECT COUNT(*) FROM hiking_events WHERE state<>'removed') AS events,
           (SELECT COUNT(*) FROM hiking_events WHERE state IN ('open','closed') AND starts_at>=UTC_TIMESTAMP()) AS upcoming,
           (SELECT COUNT(*) FROM hiking_events WHERE state='completed') AS completed,
           (SELECT COUNT(*) FROM reports WHERE NOT resolved) AS reports""", one=True)
    popular = query("SELECT t.trail_name,COUNT(*) AS saves FROM favorites f JOIN Trails t USING(trail_id) "
                    "GROUP BY t.trail_id,t.trail_name ORDER BY saves DESC,t.trail_name LIMIT 10")
    return {"stats": stats, "popular": popular}


@api.get("/admin/<section>")
@require("staff")
def admin_list(user, section):
    offset = page()
    needle = request.args.get("q", "").lower()[:150]
    if section == "users":
        status = request.args.get("status", "all")
        if status not in ("all", "suspended", "active"):
            abort(400, "Choose a valid status.")
        rows = query(
            """SELECT id,username,email,role,verified,suspended,created_at,last_seen FROM users
               WHERE (LOCATE(%s,LOWER(username))>0 OR LOCATE(%s,LOWER(email))>0)
                 AND (%s='all' OR suspended=(%s='suspended')) ORDER BY id DESC LIMIT 30 OFFSET %s""",
            (needle, needle, status, status, offset),
        )
        if user["role"] != "admin":
            for row in rows:
                row.pop("email")
    elif section == "reports":
        rows = query("SELECT * FROM reports ORDER BY resolved,id DESC LIMIT 30 OFFSET %s", (offset,))
    elif section == "audit":
        if user["role"] != "admin":
            abort(403)
        rows = query("SELECT * FROM admin_audit ORDER BY id DESC LIMIT 30 OFFSET %s", (offset,))
    elif section == "events":
        rows = query("SELECT id,title,owner_id,state,featured FROM hiking_events WHERE visibility='public' "
                     "AND LOCATE(%s,LOWER(title))>0 ORDER BY id DESC LIMIT 30 OFFSET %s", (needle, offset))
    elif section == "trails":
        rows = query("SELECT t.*,s.archived,s.image_url,s.category,s.featured FROM Trails t "
                     "LEFT JOIN trail_settings s USING(trail_id) WHERE LOCATE(%s,LOWER(t.trail_name))>0 "
                     "ORDER BY t.trail_name,t.trail_id LIMIT 30 OFFSET %s", (needle, offset))
    elif section == "settings":
        if user["role"] != "admin":
            abort(403)
        rows = query("SELECT * FROM community_settings ORDER BY name")
    else:
        abort(404)
    return {"rows": rows}


@api.post("/admin/users/<int:uid>")
@require("staff")
def manage_user(user, uid):
    payload = data()
    action = field(payload, "action", 20, True)
    if action == "role" and user["role"] == "admin":
        admins = query("SELECT id FROM users WHERE role='admin' AND verified AND NOT suspended ORDER BY id FOR UPDATE")
        if user["id"] not in {row["id"] for row in admins}:
            abort(403, "Administrator access required.")
    target = query("SELECT role FROM users WHERE id=%s FOR UPDATE", (uid,), one=True)
    if not target:
        abort(404)
    if uid == user["id"] or (target["role"] == "admin" and action != "role") or (
            user["role"] == "moderator" and target["role"] != "member"):
        abort(403, "This account is protected.")
    if action in ("suspend", "reactivate"):
        query("UPDATE users SET suspended=%s,session_version=session_version+1 WHERE id=%s",
              (action == "suspend", uid), write=True)
    elif action == "warn":
        notify(uid, "warning", field(payload, "message", 255, True))
    elif action == "role" and user["role"] == "admin":
        role = field(payload, "role", 20, True)
        if role not in ("member", "moderator", "admin"):
            abort(400, "Invalid role.")
        query("UPDATE users SET role=%s,session_version=session_version+1 WHERE id=%s", (role, uid), write=True)
    elif action == "delete" and user["role"] == "admin":
        query("DELETE FROM users WHERE id=%s", (uid,), write=True)
    else:
        abort(403, "This action requires administrator access.")
    audit(user["id"], f"user_{action}", uid)
    return {"message": "Account updated."}


@api.route("/admin/reports/<int:report_id>", methods=["GET", "POST"])
@require("staff")
def moderate(user, report_id):
    row = query("SELECT * FROM reports WHERE id=%s FOR UPDATE", (report_id,), one=True)
    if not row:
        abort(404)
    target = row["target"]
    kind = row["kind"]
    if request.method == "GET":
        audit(user["id"], "view_report", report_id)
        if kind == "user":
            subject = query("SELECT id,username,role,suspended FROM users WHERE id=%s", (target,), one=True)
        elif kind == "comment":
            subject = query("SELECT id,body,event_id,hidden FROM post_comments WHERE id=%s", (target,), one=True)
        else:
            event = event_row(target)
            subject = event_summary(event, None) if event else None
        return {"report": row, "subject": subject}
    action = field(data(), "action", 20, True)
    if action == "remove":
        if kind == "event":
            query("UPDATE hiking_events SET state='removed' WHERE id=%s", (target,), write=True)
        elif kind == "comment":
            query("UPDATE post_comments SET hidden=TRUE WHERE id=%s", (target,), write=True)
        else:
            abort(400, "Use account management for a user report.")
    elif action != "resolve":
        abort(400, "Choose a valid moderation action.")
    query("UPDATE reports SET resolved=TRUE WHERE id=%s", (report_id,), write=True)
    audit(user["id"], f"report_{action}", report_id)
    return {"message": "Report resolved."}


@api.post("/admin/events/<int:event_id>")
@require("staff")
def manage_event(user, event_id):
    action = field(data(), "action", 20, True)
    event = event_row(event_id, lock=True)
    if not event or event["visibility"] != "public":
        abort(404)
    if action == "remove":
        query("UPDATE hiking_events SET state='removed' WHERE id=%s", (event_id,), write=True)
    elif action in ("feature", "unfeature"):
        query("UPDATE hiking_events SET featured=%s WHERE id=%s", (action == "feature", event_id), write=True)
    else:
        abort(400, "Unknown action.")
    audit(user["id"], f"event_{action}", event_id)
    return {"message": "Hike updated."}


def save_trail(payload, trail_id=None):
    name = field(payload, "trail_name", 150, True)
    park_id = integer(payload.get("park_id"))
    try:
        distance = float(payload["length_miles"])
    except (ValueError, KeyError, TypeError, OverflowError):
        abort(400, "Enter valid trail mileage.")
    if not math.isfinite(distance) or not 0 < distance < 999999:
        abort(400, "Enter positive trail mileage.")
    image = field(payload, "image_url", 500)
    try:
        if image and (urlsplit(image).scheme != "https" or not urlsplit(image).hostname):
            abort(400, "Trail image URL must use HTTPS.")
    except ValueError:
        abort(400, "Invalid trail image URL.")
    metadata = (flag(payload, "archived"), image, field(payload, "category", 80), flag(payload, "featured"))
    try:
        if trail_id is None:
            trail_id = query("INSERT INTO Trails (trail_name,park_id,length_miles) VALUES (%s,%s,%s)",
                             (name, park_id, distance), write=True)
        else:
            if not query("SELECT trail_id FROM Trails WHERE trail_id=%s FOR UPDATE", (trail_id,), one=True):
                abort(404)
            query("UPDATE Trails SET trail_name=%s,park_id=%s,length_miles=%s WHERE trail_id=%s",
                  (name, park_id, distance, trail_id), write=True)
            query("UPDATE TrailFeatures SET park_id=%s WHERE trail_id=%s AND feature_type='segment'",
                  (park_id, trail_id), write=True)
        query("INSERT INTO trail_settings (trail_id,archived,image_url,category,featured) VALUES (%s,%s,%s,%s,%s) "
              "ON DUPLICATE KEY UPDATE archived=%s,image_url=%s,category=%s,featured=%s",
              (trail_id, *metadata, *metadata), write=True)
    except IntegrityError:
        abort(409, "Duplicate trail name or invalid park.")
    return trail_id


@api.post("/admin/trails")
@api.put("/admin/trails/<int:trail_id>")
@require("admin")
def manage_trail(user, trail_id=None):
    tid = save_trail(data(), trail_id)
    audit(user["id"], "trail_update" if trail_id else "trail_create", tid)
    return {"trail_id": tid, "message": "Trail saved."}


@api.post("/admin/trails/import")
@require("admin")
def import_trails(user):
    rows = data().get("trails")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 250 or not all(isinstance(row, dict) for row in rows):
        abort(400, "Provide a JSON array of 1 to 250 trail objects.")
    for row in rows:
        tid = save_trail(row)
        audit(user["id"], "trail_import", tid)
    return {"message": f"Imported {len(rows)} trails."}


@api.put("/admin/settings/<key>")
@require("admin")
def settings(user, key):
    limits = {"announcement": 255, "guidelines": 5000, "site_title": 80, "recommendation_boost": 5}
    if key not in limits:
        abort(404)
    payload = data()
    value = field(payload, "value", limits[key])
    if key == "recommendation_boost":
        try:
            boost = float(value)
        except ValueError:
            abort(400, "Enter a boost between 0 and 3.")
        if not 0 <= boost <= 3:
            abort(400, "Enter a boost between 0 and 3.")
    query("INSERT INTO community_settings VALUES (%s,%s) ON DUPLICATE KEY UPDATE value=%s",
          (key, value, value), write=True)
    if key == "announcement" and value and flag(payload, "broadcast"):
        users = query("SELECT id FROM users WHERE verified AND NOT suspended")
        for recipient in users:
            notify(recipient["id"], "announcement", value)
    audit(user["id"], f"settings_{key}")
    return {"message": "Settings saved."}
