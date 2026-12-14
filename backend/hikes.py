"""Event visibility and membership are enforced for every event operation."""
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import Response, abort, request

from community import (api, blocked, data, field, flag, friends, friendship, image_upload,
                       integer, notify, page, query, require, unpack, utcnow)


def can_view(event, uid):
    if event["state"] == "removed" or event["suspended"]:
        return False
    owner = event["owner_id"]
    if owner == uid:
        return True
    if blocked(uid, owner):
        return False
    if event["visibility"] == "public":
        return True
    relation = friendship(uid, owner)
    return bool(relation and relation["accepted"])


def event_row(event_id, *, lock=False):
    if lock:
        query("SELECT id FROM hiking_events WHERE id=%s FOR UPDATE", (event_id,), one=True)
    return query(
        """SELECT e.id,e.owner_id,e.trail_id,e.title,e.starts_at,e.visibility,e.approval,e.capacity,
                  e.state,e.details,e.featured,(e.cover IS NOT NULL) AS has_cover,u.username,
                  u.suspended,t.trail_name,t.length_miles,p.park_name,
                  (SELECT GROUP_CONCAT(DISTINCT f.difficulty SEPARATOR ', ') FROM TrailFeatures f
                    WHERE f.trail_id=e.trail_id AND f.feature_type='segment') AS trail_difficulty
           FROM hiking_events e JOIN users u ON u.id=e.owner_id JOIN Trails t ON t.trail_id=e.trail_id
           LEFT JOIN Parks p ON p.park_id=t.park_id WHERE e.id=%s""", (event_id,), one=True,
    )


def visible_event(event_id, uid, lock=False):
    event = event_row(event_id, lock=lock)
    if not event or not can_view(event, uid):
        abort(404, "Hike unavailable.")
    return event


def eligible_members(event):
    return [member for member in query(
        """SELECT u.id,u.username,m.status FROM event_members m
           JOIN users u ON u.id=m.user_id WHERE m.event_id=%s AND NOT u.suspended
           ORDER BY u.username""", (event["id"],),
    ) if can_view(event, member["id"])]


def accepted_count(event_id):
    return query("SELECT COUNT(*) AS n FROM event_members WHERE event_id=%s AND status='accepted'",
                 (event_id,), one=True)["n"]


def event_summary(event, uid, include_details=False):
    details = unpack(event["details"])
    details.pop("meeting_location", None)
    instructions = details.pop("instructions", None)
    result = {k: v for k, v in event.items() if k not in ("details", "suspended")}
    result["details"] = details
    result["starts_at"] = event["starts_at"].isoformat() + "Z"
    if not include_details:
        return result
    owner = uid == event["owner_id"]
    members = eligible_members(event)
    membership = next((m["status"] for m in members if m["id"] == uid), None)
    result["membership"] = membership
    result["participants"] = [m for m in members if (owner or m["status"] == "accepted")
                              and not blocked(uid, m["id"])]
    result["accepted_count"] = accepted_count(event["id"])
    if owner or membership == "accepted":
        details["meeting_location"] = unpack(event["details"]).get("meeting_location", "")
        details["instructions"] = instructions
    result["comments"] = [row for row in query(
        """SELECT c.id,c.user_id,c.body,c.created_at,u.username FROM post_comments c JOIN users u ON u.id=c.user_id
           WHERE c.event_id=%s AND NOT c.hidden AND NOT u.suspended ORDER BY c.id DESC LIMIT 30 OFFSET %s""",
        (event["id"], page()),
    ) if not blocked(uid, row["user_id"]) and can_view(event, row["user_id"])]
    result["likes"] = query("SELECT user_id FROM post_likes WHERE event_id=%s", (event["id"],))
    result["likes"] = [x for x in result["likes"] if can_view(event, x["user_id"])
                       and not blocked(uid, x["user_id"])]
    result["liked"] = any(x["user_id"] == uid for x in result["likes"])
    result["likes"] = len(result["likes"])
    return result


@api.get("/events")
@require()
def feed(user):
    uid = user["id"]
    view = request.args.get("view", "for_you")
    criteria = {
        "for_you": "e.starts_at>=UTC_TIMESTAMP() AND e.state IN ('open','closed')",
        "friends": "c.accepted AND e.starts_at>=UTC_TIMESTAMP() AND e.state IN ('open','closed')",
        "public": "e.visibility='public' AND e.starts_at>=UTC_TIMESTAMP() AND e.state IN ('open','closed')",
        "upcoming": "e.starts_at>=UTC_TIMESTAMP() AND e.state IN ('open','closed')",
        "mine": "(e.owner_id=%s OR m.user_id IS NOT NULL OR i.user_id IS NOT NULL)",
        "past": "(e.starts_at<UTC_TIMESTAMP() OR e.state IN ('completed','cancelled'))",
    }
    if view not in criteria:
        abort(400, "Unknown feed view.")
    filters = [criteria[view]]
    values = [uid, uid, uid, uid, uid, uid, uid, uid]
    if view == "mine":
        values.append(uid)
    for key, expression in (("location", "LOCATE(%s,LOWER(COALESCE(p.park_name,'')))>0"),
                            ("difficulty", """(LOCATE(%s, LOWER(COALESCE(JSON_UNQUOTE(JSON_EXTRACT(e.details,'$.difficulty')),'')))>0
                                  OR EXISTS (SELECT 1 FROM TrailFeatures tf WHERE tf.trail_id=e.trail_id
                                    AND LOCATE(%s,LOWER(tf.difficulty))>0))""")):
        if request.args.get(key):
            filters.append(expression)
            values.extend([request.args[key].lower()[:150]] * (2 if key == "difficulty" else 1))
    if request.args.get("from"):
        try:
            after = datetime.fromisoformat(request.args["from"])
        except ValueError:
            abort(400, "Enter a valid start date.")
        filters.append("e.starts_at >= %s")
        values.append(after)
    if request.args.get("miles"):
        try:
            miles = Decimal(request.args["miles"])
            if not miles.is_finite() or not Decimal(".1") <= miles <= 500:
                raise InvalidOperation
        except InvalidOperation:
            abort(400, "Enter a maximum distance from 0.1 to 500 miles.")
        filters.append("t.length_miles<=%s")
        values.append(miles)
    values.append(page())
    order = "e.featured DESC,(m.user_id IS NOT NULL OR c.accepted OR own_favorite.trail_id IS NOT NULL) DESC,e.starts_at" if view == "for_you" else "e.starts_at DESC" if view == "past" else "e.starts_at"
    rows = query(
        f"""SELECT e.id,e.owner_id,e.trail_id,e.title,e.starts_at,e.visibility,e.approval,e.capacity,
                   e.state,e.details,e.featured,(e.cover IS NOT NULL) AS has_cover,u.username,u.suspended,
                   t.trail_name,t.length_miles,p.park_name
            FROM hiking_events e JOIN users u ON u.id=e.owner_id JOIN Trails t ON t.trail_id=e.trail_id
            LEFT JOIN Parks p ON p.park_id=t.park_id
            LEFT JOIN connections c ON c.low_id=LEAST(%s,e.owner_id) AND c.high_id=GREATEST(%s,e.owner_id)
            LEFT JOIN event_members m ON m.event_id=e.id AND m.user_id=%s
            LEFT JOIN event_invitations i ON i.event_id=e.id AND i.user_id=%s
            LEFT JOIN favorites own_favorite ON own_favorite.user_id=%s AND own_favorite.trail_id=e.trail_id
            WHERE NOT u.suspended AND e.state<>'removed'
              AND (e.owner_id=%s OR e.visibility='public' OR c.accepted)
              AND NOT EXISTS (SELECT 1 FROM blocks b WHERE (b.owner_id=%s AND b.target_id=e.owner_id)
                     OR (b.target_id=%s AND b.owner_id=e.owner_id))
              AND {" AND ".join(filters)} ORDER BY {order},e.id LIMIT 30 OFFSET %s""", tuple(values),
    )
    return {"events": [event_summary(e, uid) for e in rows]}


def event_values(payload):
    trail_id = integer(payload.get("trail_id"))
    trail = query("SELECT t.trail_id FROM Trails t LEFT JOIN trail_settings s USING(trail_id) "
                  "WHERE t.trail_id=%s AND NOT COALESCE(s.archived,FALSE)", (trail_id,), one=True)
    if not trail:
        abort(400, "Choose an available trail.")
    title = field(payload, "title", 150, True)
    try:
        starts = datetime.fromisoformat(field(payload, "starts_at", 64, True))
        if starts.utcoffset() is None:
            raise ValueError
        starts = starts.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
        if starts <= utcnow() or starts.year > 2100:
            raise ValueError
    except (ValueError, OverflowError):
        abort(400, "Choose a future date and time with a timezone.")
    visibility = field(payload, "visibility", 10, True)
    if visibility not in ("public", "friends"):
        abort(400, "Choose valid event visibility.")
    capacity = integer(payload["capacity"], maximum=500) if payload.get("capacity") not in (None, "") else None
    details = {key: field(payload, key, length) for key, length in (
        ("description", 2000), ("meeting_location", 250), ("duration", 50), ("pace", 50),
        ("difficulty", 50), ("instructions", 1000),
    )}
    return trail_id, title, starts, visibility, flag(payload, "approval"), capacity, json.dumps(details)


@api.post("/events")
@require()
def create_event(user):
    values = event_values(data())
    event_id = query("INSERT INTO hiking_events (owner_id,trail_id,title,starts_at,visibility,approval,capacity,details) "
                     "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", (user["id"], *values), write=True)
    if values[3] == "friends":
        for friend in friends(user["id"]):
            notify(friend["id"], "friends_hike", f"@{user['username']} posted a friends-only hike.")
    return {"id": event_id, "message": "Hike published."}, 201


@api.get("/events/<int:event_id>")
@require()
def show_event(user, event_id):
    return event_summary(visible_event(event_id, user["id"]), user["id"], True)


@api.get("/events/<int:event_id>/cover")
@require()
def cover(user, event_id):
    visible_event(event_id, user["id"])
    row = query("SELECT cover FROM hiking_events WHERE id=%s", (event_id,), one=True)
    if not row["cover"]:
        abort(404)
    return Response(row["cover"], mimetype="image/jpeg")


@api.put("/events/<int:event_id>/cover")
@require()
def save_cover(user, event_id):
    event = visible_event(event_id, user["id"], True)
    if event["owner_id"] != user["id"]:
        abort(403, "Only the organizer can update this hike.")
    query("UPDATE hiking_events SET cover=%s WHERE id=%s", (image_upload(), event_id), write=True)
    return {"message": "Cover updated."}


def organizer(event, uid):
    if event["owner_id"] != uid:
        abort(403, "Only the organizer can manage this hike.")


def update_members(event, message):
    for member in eligible_members(event):
        if member["status"] != "declined":
            notify(member["id"], "event_change", message)


@api.put("/events/<int:event_id>")
@require()
def edit_event(user, event_id):
    event = visible_event(event_id, user["id"], True)
    organizer(event, user["id"])
    if event["state"] not in ("open", "closed"):
        abort(409, "This hike can no longer be edited.")
    values = event_values(data())
    previous = eligible_members(event)
    affected = {**event, "visibility": values[3]}
    members = [member for member in previous if can_view(affected, member["id"])]
    losing_access = [member for member in previous if member not in members]
    remaining = accepted_count(event_id) - sum(m["status"] == "accepted" for m in losing_access)
    if values[5] is not None and remaining > values[5]:
        abort(409, "Capacity is below the number of accepted participants.")
    query("UPDATE hiking_events SET trail_id=%s,title=%s,starts_at=%s,visibility=%s,approval=%s,capacity=%s,details=%s "
          "WHERE id=%s", (*values, event_id), write=True)
    if values[3] != event["visibility"]:
        for member in losing_access:
            query("DELETE FROM event_members WHERE event_id=%s AND user_id=%s",
                  (event_id, member["id"]), write=True)
            query("DELETE FROM event_invitations WHERE event_id=%s AND user_id=%s",
                  (event_id, member["id"]), write=True)
            notify(member["id"], "event_change", "A hike you joined is no longer available to you.")
    update_members(affected, "An organizer updated a hike you joined.")
    return {"message": "Hike updated."}


@api.post("/events/<int:event_id>/state")
@require()
def change_state(user, event_id):
    event = visible_event(event_id, user["id"], True)
    organizer(event, user["id"])
    state = field(data(), "state", 20, True)
    if event["state"] not in ("open", "closed") or state not in ("open", "closed", "cancelled", "completed"):
        abort(409, "This state change is unavailable.")
    if (state == "completed" and event["starts_at"] > utcnow()) or (state == "open" and event["starts_at"] <= utcnow()):
        abort(409, "This action is unavailable at the scheduled time.")
    query("UPDATE hiking_events SET state=%s WHERE id=%s", (state, event_id), write=True)
    update_members(event, f"An organizer marked your hike as {state}.")
    return {"message": "Hike status updated."}


@api.post("/events/<int:event_id>/participation")
@require()
def participation(user, event_id):
    uid = user["id"]
    event = visible_event(event_id, uid, True)
    payload = data()
    action = field(payload, "action", 20, True)
    if action == "withdraw":
        if event["state"] == "completed":
            abort(409, "This hike is already completed.")
        query("DELETE FROM event_members WHERE event_id=%s AND user_id=%s", (event_id, uid), write=True)
        return {"message": "You withdrew from the hike."}
    target = uid
    if action in ("accept", "decline", "remove"):
        organizer(event, uid)
        target = integer(payload.get("user_id"))
        if not can_view(event, target):
            abort(404, "Participant unavailable.")
    state = event["state"]
    upcoming = event["starts_at"] > utcnow()
    if state not in ("open", "closed") or (action == "join" and (state != "open" or not upcoming)) or (
            action == "accept" and not upcoming):
        abort(409, "Registration is closed.")
    if target == event["owner_id"]:
        abort(400, "The organizer is already hosting this hike.")
    members = eligible_members(event)
    existing = next((m for m in members if m["id"] == target), None)
    if action == "remove":
        if not existing:
            abort(404, "Participant unavailable.")
        query("DELETE FROM event_members WHERE event_id=%s AND user_id=%s", (event_id, target), write=True)
        notify(target, "participation", "An organizer removed you from a hike.")
        return {"message": "Participant removed."}
    if action in ("accept", "decline") and (not existing or existing["status"] != "pending"):
        abort(409, "This request is no longer pending.")
    if action not in ("join", "accept", "decline"):
        abort(400, "Unknown participation action.")
    if action == "join" and existing:
        abort(409, "You already have a participation record for this hike.")
    status = "declined" if action == "decline" else "pending" if action == "join" and event["approval"] else "accepted"
    if status != "declined" and event["capacity"] is not None and accepted_count(event_id) >= event["capacity"]:
        abort(409, "This hike is full.")
    query("INSERT INTO event_members VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE status=%s",
          (event_id, target, status, status), write=True)
    if status == "pending":
        notify(event["owner_id"], "join_request", f"@{user['username']} requested to join your hike.")
    elif action != "join":
        notify(target, "participation", f"Your hike request was {status}.")
    return {"message": f"Participation status: {status}."}


@api.post("/events/<int:event_id>/invite")
@require()
def invite(user, event_id):
    uid = user["id"]
    event = visible_event(event_id, uid, True)
    if event["state"] != "open" or event["starts_at"] <= utcnow():
        abort(409, "Registration is closed.")
    target = integer(data().get("user_id"))
    relation = friendship(uid, target)
    if not relation or not relation["accepted"] or blocked(uid, target) or not can_view(event, target):
        abort(404, "This friend cannot access the hike.")
    if not query("SELECT id FROM users WHERE id=%s AND NOT suspended", (target,), one=True):
        abort(404, "Friend unavailable.")
    if not query("SELECT 1 FROM event_invitations WHERE event_id=%s AND user_id=%s",
                 (event_id, target), one=True):
        query("INSERT INTO event_invitations VALUES (%s,%s)", (event_id, target), write=True)
        notify(target, "invite", "A friend invited you to a hike. See My Hikes.")
    return {"message": "Invitation saved."}


@api.post("/events/<int:event_id>/comment")
@require()
def comment(user, event_id):
    event = visible_event(event_id, user["id"], True)
    if event["state"] == "cancelled":
        abort(409, "This hike was cancelled.")
    body = field(data(), "body", 1500, True)
    comment_id = query("INSERT INTO post_comments (event_id,user_id,body) VALUES (%s,%s,%s)",
                       (event_id, user["id"], body), write=True)
    if event["owner_id"] != user["id"]:
        notify(event["owner_id"], "comment", "Someone commented on your hike.")
    return {"id": comment_id, "message": "Comment added."}, 201


@api.put("/events/<int:event_id>/like")
@require()
def like(user, event_id):
    event = visible_event(event_id, user["id"], True)
    params = event_id, user["id"]
    liked = flag(data(), "liked")
    if liked:
        if not query("SELECT 1 FROM post_likes WHERE event_id=%s AND user_id=%s", params, one=True):
            query("INSERT INTO post_likes VALUES (%s,%s)", params, write=True)
            if event["owner_id"] != user["id"]:
                notify(event["owner_id"], "like", "Someone liked your hike.")
    else:
        query("DELETE FROM post_likes WHERE event_id=%s AND user_id=%s", params, write=True)
    return {"liked": liked}


@api.get("/notifications")
@require("account")
def notifications(user):
    return {"notifications": query(
        "SELECT id,kind,message,seen,created_at FROM notifications WHERE user_id=%s ORDER BY id DESC LIMIT 30 OFFSET %s",
        (user["id"], page()),
    )}


@api.post("/notifications/read")
@require("account")
def mark_read(user):
    nid = data().get("id")
    if nid is None:
        query("UPDATE notifications SET seen=TRUE WHERE user_id=%s", (user["id"],), write=True)
    else:
        query("UPDATE notifications SET seen=TRUE WHERE user_id=%s AND id=%s",
              (user["id"], integer(nid)), write=True)
    return {"message": "Notifications updated."}


def reminders():
    """Run with Flask CLI from a scheduler. Lock each event before evaluating recipients."""
    rows = query("SELECT id FROM hiking_events WHERE state IN ('open','closed') AND starts_at>%s AND starts_at<=%s",
                 (utcnow(), utcnow() + timedelta(hours=24)))
    from community import commit
    for row in rows:
        event = event_row(row["id"], lock=True)
        if (not event or event["suspended"] or event["state"] not in ("open", "closed")
                or not utcnow() < event["starts_at"] <= utcnow() + timedelta(hours=24)):
            commit()
            continue
        for uid in [event["owner_id"], *(m["id"] for m in eligible_members(event) if m["status"] == "accepted")]:
            key = (event["id"], uid, event["starts_at"])
            if not query("SELECT 1 FROM reminders WHERE event_id=%s AND user_id=%s AND starts_at=%s", key, one=True):
                query("INSERT INTO reminders VALUES (%s,%s,%s)", key, write=True)
                notify(uid, "reminder", "You have a hike starting within 24 hours. See My Hikes.")
        commit()
