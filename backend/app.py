import os
import mysql.connector
from pathlib import Path
from flask import Flask, g, send_from_directory, request
from datetime import timedelta
from werkzeug.exceptions import HTTPException
import math
from advanced import recommend, compare, plan
from db import connect
from community import api, audit, commit, csrf, limit, query, require
from commands import register_commands
import accounts
import hikes
import trails_social
import admin

APP_DIR = Path(__file__).resolve().parent
FRONTEND_CANDIDATES = [APP_DIR.parent / "frontend", APP_DIR / "frontend", APP_DIR]
FRONTEND_DIR = next(
    (directory for directory in FRONTEND_CANDIDATES if (directory / "index.html").is_file()),
    APP_DIR
)

app = Flask(__name__)
secret = os.getenv("SECRET_KEY", "")
if len(secret) < 32 or secret.startswith("replace_with_"):
    raise RuntimeError("Set SECRET_KEY to a random value of at least 32 characters in .env.")
app.config.update(
    SECRET_KEY=secret,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SESSION_REFRESH_EACH_REQUEST=False,
    MAX_CONTENT_LENGTH=2 * 1024 * 1024 + 16384,
)
app.register_blueprint(api)
register_commands(app)


@app.teardown_appcontext
def close_community_db(error):
    db = g.pop("community_db", None)
    if db is not None:
        db.close()


@app.errorhandler(mysql.connector.Error)
def database_error(error):
    app.logger.error("Database request failed (errno %s)", error.errno)
    return {"error": "Database request failed. Check the server configuration and migrations."}, 503


@app.errorhandler(HTTPException)
def http_error(error):
    if request.path.startswith("/api/"):
        return {"error": error.description}, error.code
    return error


@app.after_request
def response_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' https: data:; "
        "frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
    )
    return response


@app.get("/community/<path:page>")
def community_page(page):
    if page.startswith("admin") and page != "admin":
        return {"error": "Page not found."}, 404
    return send_from_directory(FRONTEND_DIR, "community.html")


@app.get("/assets/<name>")
def community_asset(name):
    if name not in ("community.css", "community.js", "shared.js", "index.js", "trail.js", "tools.js"):
        return {"error": "Asset not found."}, 404
    return send_from_directory(FRONTEND_DIR, name)



@app.route("/")
def home():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/test-db")
def test_database():
    connection = None

    try:
        connection = connect()

        cursor = connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM Trails")
        total_trails = cursor.fetchone()[0]
        cursor.close()

        return f"Database connected! Total trails: {total_trails}"

    except (mysql.connector.Error, KeyError) as error:
        app.logger.error("Database connection failed: %s", error)
        return "Database connection failed.", 500

    finally:
        if connection is not None and connection.is_connected():
            connection.close()

@app.route("/api/trails")
def get_trails():
    connection = connect()

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                t.trail_id,
                t.trail_name,
                p.park_name,
                COALESCE(p.latitude, pc.latitude) AS park_latitude,
                COALESCE(p.longitude, pc.longitude) AS park_longitude,
                t.length_miles,
                ts.image_url, ts.category, COALESCE(ts.featured,FALSE) AS featured,

                GROUP_CONCAT(
                    DISTINCT a.activity_name
                    ORDER BY a.activity_name
                    SEPARATOR ', '
                ) AS activities,

                GROUP_CONCAT(
                    DISTINCT NULLIF(s.difficulty, '')
                    ORDER BY s.difficulty
                    SEPARATOR ', '
                ) AS difficulty,

                GROUP_CONCAT(
                    DISTINCT NULLIF(s.accessibility, '')
                    ORDER BY s.accessibility
                    SEPARATOR ', '
                ) AS accessibility,

                GROUP_CONCAT(
                    DISTINCT NULLIF(s.status, '')
                    ORDER BY s.status
                    SEPARATOR ', '
                ) AS status

            FROM Trails AS t
            LEFT JOIN trail_settings ts ON ts.trail_id=t.trail_id

            LEFT JOIN Parks AS p
                ON t.park_id = p.park_id

            LEFT JOIN (
                SELECT park_id, AVG(latitude) AS latitude, AVG(longitude) AS longitude
                FROM TrailFeatures WHERE feature_type='trailhead'
                  AND latitude IS NOT NULL AND longitude IS NOT NULL
                GROUP BY park_id
            ) AS pc ON pc.park_id=t.park_id

            LEFT JOIN TrailFeatures AS s
                ON t.trail_id = s.trail_id
               AND s.feature_type = 'segment'

            LEFT JOIN TrailActivities AS ta
                ON t.trail_id = ta.trail_id

            LEFT JOIN Activities AS a
                ON ta.activity_id = a.activity_id

            WHERE NOT COALESCE(ts.archived,FALSE)
            GROUP BY
                t.trail_id,
                t.trail_name,
                p.park_name, p.latitude, p.longitude, pc.latitude, pc.longitude,
                t.length_miles, ts.image_url, ts.category, ts.featured

            ORDER BY t.trail_name
        """)

        trails = cursor.fetchall()

        return {
            "total": len(trails),
            "trails": trails
        }

    finally:
        cursor.close()
        connection.close()

@app.route("/trail/<int:trail_id>")
def trail_detail_page(trail_id):
    return send_from_directory(FRONTEND_DIR, "trail.html")


@app.route("/api/trails/<int:trail_id>")
def get_trail_details(trail_id):
    connection = connect()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                t.trail_id,
                t.trail_name,
                t.length_miles, ts.image_url, ts.category,
                p.park_id,
                p.park_name,
                p.park_code,
                p.address AS park_address,
                p.latitude AS park_latitude,
                p.longitude AS park_longitude
            FROM Trails AS t
            LEFT JOIN Parks AS p
                ON t.park_id = p.park_id
            LEFT JOIN trail_settings ts ON ts.trail_id=t.trail_id
            WHERE t.trail_id = %s AND NOT COALESCE(ts.archived,FALSE)
        """, (trail_id,))
        trail = cursor.fetchone()

        if trail is None:
            return {"error": "Trail not found."}, 404

        cursor.execute("""
            SELECT DISTINCT a.activity_name
            FROM TrailActivities AS ta
            JOIN Activities AS a
                ON ta.activity_id = a.activity_id
            WHERE ta.trail_id = %s
            ORDER BY a.activity_name
        """, (trail_id,))
        trail["activities"] = [row["activity_name"] for row in cursor.fetchall()]

        feature_columns = """
            feature_id,
            feature_type,
            odnr_objectid,
            feature_name,
            latitude,
            longitude,
            segment_length,
            difficulty,
            accessibility,
            surface_type,
            status,
            division_code
        """

        cursor.execute(f"""
            SELECT {feature_columns}
            FROM TrailFeatures
            WHERE trail_id = %s AND feature_type = 'segment'
            ORDER BY feature_name, odnr_objectid
        """, (trail_id,))
        trail["segments"] = cursor.fetchall()

        cursor.execute(f"""
            SELECT {feature_columns}
            FROM TrailFeatures
            WHERE feature_type = 'trailhead'
              AND (trail_id = %s OR park_id = %s)
            ORDER BY feature_name, odnr_objectid
        """, (trail_id, trail["park_id"]))
        trail["trailheads"] = cursor.fetchall()

        return trail

    finally:
        cursor.close()
        connection.close()


@app.route("/api/trailheads")
def get_trailheads():
    connection = connect()

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                f.feature_id,
                f.odnr_objectid,
                f.feature_name,
                f.feature_type,
                f.latitude,
                f.longitude,
                p.park_name,
                p.park_code
            FROM TrailFeatures AS f
            LEFT JOIN Parks AS p
                ON f.park_id = p.park_id
            WHERE f.feature_type = 'trailhead'
            ORDER BY p.park_name, f.feature_name
        """)

        trailheads = cursor.fetchall()

        return {
            "total": len(trailheads),
            "trailheads": trailheads
        }

    finally:
        cursor.close()
        connection.close()

@app.route("/style.css")
def stylesheet():
    return send_from_directory(FRONTEND_DIR, "style.css")


@app.route('/tools')
def tools_page():
    return send_from_directory(FRONTEND_DIR, 'tools.html')

@app.route('/api/advanced/<mode>', methods=['POST'])
def advanced_api(mode):
    p=request.get_json(silent=True) or {}
    if not isinstance(p, dict): return {'error':'Expected a JSON object'},400
    try:
        rows=get_trails()['trails']
        if mode=='recommend':
            miles=float(p.get('miles',3))
            if not math.isfinite(miles) or miles<=0: raise ValueError('Enter positive mileage')
            return {'results':recommend(rows,str(p.get('activity','')),str(p.get('difficulty','')),miles,p.get('accessible') is True)}
        if mode=='compare':
            ids=list(dict.fromkeys(int(i) for i in p['ids']))
            if not 2<=len(ids)<=4: raise ValueError('Select 2 to 4 distinct trails')
            return compare(rows,ids)
        if mode=='plan':
            minutes,speed,buffer=map(float,(p['minutes'],p['speed'],p.get('buffer',15)))
            if not all(map(math.isfinite,(minutes,speed,buffer))) or minutes<=0 or speed<=0 or buffer<0 or not p.get('activity'): raise ValueError('Enter activity, positive time and speed, and nonnegative buffer')
            return {'results':plan(rows,str(p['activity']),minutes,speed,buffer)}
        return {'error':'Unknown function'},404
    except (ValueError,TypeError,KeyError,OverflowError) as e:
        return {'error':str(e)},400

@app.route('/api/parks')
def parks_api():
    c=connect()
    try:
        cur=c.cursor(dictionary=True); cur.execute('SELECT park_id, park_name FROM Parks ORDER BY park_name'); return {'parks':cur.fetchall()}
    finally: c.close()

@app.route('/api/manage/trails',methods=['POST'])
@app.route('/api/manage/trails/<int:trail_id>',methods=['PUT','DELETE'])
@require("admin")
def manage_trail(user, trail_id=None):
    """Keep legacy CRUD URLs under the same role and CSRF checks."""
    csrf()
    limit("write", 160, 60)
    if request.method == "DELETE":
        trail = query("SELECT trail_id FROM Trails WHERE trail_id=%s FOR UPDATE", (trail_id,), one=True)
        if not trail:
            return {"error": "Trail not found."}, 404
        query("INSERT INTO trail_settings (trail_id,archived) VALUES (%s,TRUE) "
              "ON DUPLICATE KEY UPDATE archived=TRUE", (trail_id,), write=True)
        action = "archive"
    else:
        from community import data
        trail_id = admin.save_trail(data(), trail_id)
        action = "save"
    audit(user["id"], f"trail_{action}", trail_id)
    commit()
    return {"trail_id": trail_id, "message": "Archived" if action == "archive" else "Saved"}, 201 if request.method == "POST" else 200


if __name__=='__main__':
    app.run(debug=False)
