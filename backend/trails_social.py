"""Favorites and content-based recommendations over the existing trail catalog."""
from collections import Counter
from math import asin, cos, isfinite, radians, sin, sqrt
from statistics import mean

from flask import abort, current_app, request

from advanced import available, length, recommend, similarity, tokens
from community import api, data, flag, query, require, unpack


@api.get("/favorites")
@require()
def favorites(user):
    return {"favorites": query(
        """SELECT f.trail_id,f.created_at,t.trail_name,t.length_miles,p.park_name,COALESCE(s.archived,FALSE) AS archived
           FROM favorites f JOIN Trails t USING(trail_id) LEFT JOIN Parks p ON p.park_id=t.park_id
           LEFT JOIN trail_settings s USING(trail_id) WHERE f.user_id=%s ORDER BY f.created_at DESC,f.trail_id""", (user["id"],),
    )}


@api.put("/favorites/<int:trail_id>")
@require()
def save_favorite(user, trail_id):
    saved = flag(data(), "saved")
    if saved:
        if not query("SELECT t.trail_id FROM Trails t LEFT JOIN trail_settings s USING(trail_id) "
                     "WHERE t.trail_id=%s AND NOT COALESCE(s.archived,FALSE)", (trail_id,), one=True):
            abort(404, "Trail unavailable.")
        query("INSERT INTO favorites (user_id,trail_id) VALUES (%s,%s) ON DUPLICATE KEY UPDATE trail_id=%s",
              (user["id"], trail_id, trail_id), write=True)
    else:
        query("DELETE FROM favorites WHERE user_id=%s AND trail_id=%s", (user["id"], trail_id), write=True)
    return {"saved": saved}


@api.put("/trail-views/<int:trail_id>")
@require()
def record_view(user, trail_id):
    if unpack(user["profile"]).get("track_views", True) and query(
            "SELECT trail_id FROM Trails WHERE trail_id=%s", (trail_id,), one=True):
        query("INSERT INTO trail_interactions (user_id,trail_id) VALUES (%s,%s) "
              "ON DUPLICATE KEY UPDATE viewed_at=UTC_TIMESTAMP()", (user["id"], trail_id), write=True)
    return {"ok": True}


def distance_to_park(trail, coords):
    if not coords or trail.get("park_latitude") is None or trail.get("park_longitude") is None:
        return None
    lat, lon, park_lat, park_lon = map(radians, (*coords, float(trail["park_latitude"]), float(trail["park_longitude"])))
    a = sin((park_lat - lat) / 2)**2 + cos(lat) * cos(park_lat) * sin((park_lon - lon) / 2)**2
    return 3958.8 * 2 * asin(sqrt(min(1, max(0, a))))


def personalized(rows, prefs, saved_ids, viewed_ids, completed_ids, popularity, boost=1, coords=None):
    saved_set, completed_set, viewed_set = set(saved_ids), set(completed_ids), set(viewed_ids)
    by_id = {t["trail_id"]: t for t in rows}
    saved = [by_id[i] for i in saved_ids if i in by_id][:30]
    history = [by_id[i] for i in dict.fromkeys([*completed_ids, *viewed_ids]) if i in by_id][:30]
    saved_lengths = [miles for trail in saved if (miles := length(trail)) is not None]
    target = prefs.get("miles") or (mean(saved_lengths) if saved_lengths else 3)
    activity = tokens(prefs.get("activities"))
    difficulty = prefs.get("difficulty", "").casefold()
    experience = prefs.get("experience", "").casefold()
    preferred_park = prefs.get("preferred_park", "").casefold()
    favorite_parks = Counter(t["park_name"] for t in saved if t.get("park_name"))
    candidates = []
    for trail in rows:
        tid = trail["trail_id"]
        distance = length(trail)
        if tid in saved_set or tid in completed_set or not available(trail) or distance is None:
            continue
        terms = [(35 * max(0, 1 - abs(distance - target) / target), "Matches your preferred distance")]
        if activity & tokens(trail.get("activities")):
            terms.append((12, "Matches your preferred activities"))
        difficulty_tokens = tokens(trail.get("difficulty"))
        if difficulty and difficulty in difficulty_tokens:
            terms.append((12, "Matches your preferred difficulty"))
        elif not difficulty and experience == "beginner" and difficulty_tokens & {"easy", "easiest"}:
            terms.append((6, "Reported easy trail for your selected experience level"))
        park = trail.get("park_name") or ""
        if park and (favorite_parks[park] or (preferred_park and preferred_park in park.casefold())):
            terms.append((12, "In a park you prefer"))
        nearest = max(saved, key=lambda sample: similarity(sample, trail), default=None)
        sim = similarity(nearest, trail) if nearest else 0
        if nearest:
            terms.append((sim * .3 * boost, f"Similar to {nearest['trail_name']}"))
        if history:
            terms.append((max(similarity(sample, trail) for sample in history) * .12,
                          "Similar to a trail you viewed or completed"))
        proximity = distance_to_park(trail, coords)
        if proximity is not None and proximity < 50:
            terms.append((10 * (1 - proximity / 50), "Near your current location"))
        if tid in popularity:
            terms.append((min(popularity[tid], 5) * 3, "Saved by friends who share favorites"))
        candidates.append(dict(trail, score=round(sum(value for value, _ in terms), 2),
                               reason=" · ".join(label for value, label in sorted(terms, reverse=True)[:3] if value)
                               or "A trail to explore", similarity=sim,
                               friend_saves=popularity.get(tid, 0),
                               park_distance_miles=round(proximity, 1) if proximity is not None else None))
    ranked = sorted(candidates, key=lambda t: (-t["score"], t["trail_id"]))
    sections = {
        "Recommended for You": ranked[:12] if saved or history or prefs.get("miles") or activity or difficulty or preferred_park or popularity or experience or coords else recommend(rows)[:12],
        "Similar to Your Favorites": sorted((t for t in ranked if t["similarity"] > 0),
                                            key=lambda t: -t["similarity"])[:8],
        "Popular Among Your Friends": sorted((t for t in ranked if t["friend_saves"]),
                                             key=lambda t: -t["friend_saves"])[:8],
        "Trails in Your Preferred Park": [t for t in ranked if preferred_park and
                                          preferred_park in (t.get("park_name") or "").casefold()][:8],
        "Explore Something New": [t for t in ranked if t["trail_id"] not in viewed_set and
                                  t.get("park_name") not in favorite_parks][:8],
    }
    if saved:
        sections[f"Because You Saved {saved[0]['trail_name']}"] = sorted(
            ranked, key=lambda t: -similarity(saved[0], t))[:8]
    if coords:
        sections["Trails Near You"] = sorted((t for t in ranked if t["park_distance_miles"] is not None),
                                             key=lambda t: t["park_distance_miles"])[:8]
    return sections


def ids(sql, uid):
    return [r["trail_id"] for r in query(sql, (uid,))]


@api.route("/recommendations", methods=["GET", "POST"])
@require()
def recommendations(user):
    uid = user["id"]
    coords = None
    if request.method == "POST":
        payload = data()
        try:
            lat, lon = float(payload["lat"]), float(payload["lon"])
            if not all(map(isfinite, (lat, lon))) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
            coords = (lat, lon)
        except (KeyError, ValueError, TypeError, OverflowError):
            abort(400, "Invalid location coordinates.")
    rows = current_app.view_functions["get_trails"]()["trails"]
    saved = ids("SELECT trail_id FROM favorites WHERE user_id=%s ORDER BY created_at DESC", uid)
    views = ids("SELECT trail_id FROM trail_interactions WHERE user_id=%s ORDER BY viewed_at DESC LIMIT 30", uid)
    completed = [row["trail_id"] for row in query(
        """SELECT DISTINCT e.trail_id FROM hiking_events e
           LEFT JOIN event_members m ON m.event_id=e.id AND m.user_id=%s
           WHERE e.state='completed' AND (e.owner_id=%s OR m.status='accepted')""", (uid, uid))]
    popularity = {row["trail_id"]: row["n"] for row in query(
        """SELECT f.trail_id,COUNT(*) AS n FROM connections c
           JOIN users u ON u.id=IF(c.low_id=%s,c.high_id,c.low_id)
           JOIN favorites f ON f.user_id=u.id
           WHERE (c.low_id=%s OR c.high_id=%s) AND c.accepted AND NOT u.suspended
           AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.share_favorites')),'false')='true'
           AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(u.profile,'$.visibility')),'public')<>'private'
           GROUP BY f.trail_id""", (uid, uid, uid))}
    setting = query("SELECT value FROM community_settings WHERE name='recommendation_boost'", one=True)
    return {"sections": personalized(rows, unpack(user["profile"]), saved, views, completed, popularity,
                                     float(setting["value"]) if setting else 1, coords)}
