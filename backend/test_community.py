"""Run unit checks by default, or add database integration with TOUCHGRASS_TEST_DB=1."""
import io
import os
import re
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import mysql.connector
from PIL import Image

os.environ.setdefault("SECRET_KEY", secrets.token_hex(32))

from app import app
from community import utcnow
from trails_social import personalized

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = (ROOT / "database/schema.sql").read_text()
MIGRATION = (ROOT / "database/migrations/001_community.sql").read_text()
BASE_SCHEMA = SCHEMA.partition("-- Community tables")[0]
BASE_SCHEMA = "\n".join(line for line in BASE_SCHEMA.splitlines()
                        if not line.startswith(("CREATE DATABASE", "USE ")))


class UnitTests(unittest.TestCase):
    def test_default_and_favorite_recommendations(self):
        def trail(tid, name, miles, status="Open"):
            return {"trail_id": tid, "trail_name": name, "length_miles": miles, "status": status,
                    "park_name": "Park", "activities": "Hike", "difficulty": "Easy"}
        rows = [trail(1, "Saved hike", 5), trail(2, "Similar hike", 5.2), trail(3, "Closed", 5, "Closed")]
        baseline = personalized(rows, {}, [], [], [], {})
        self.assertTrue(baseline["Recommended for You"])
        result = personalized(rows, {"age": 89, "sex": "Unspecified"}, [1], [], [], {2: 2})
        self.assertEqual([t["trail_id"] for t in result["Recommended for You"]], [2])
        self.assertIn("Saved hike", result["Similar to Your Favorites"][0]["reason"])
        self.assertEqual(result["Popular Among Your Friends"][0]["friend_saves"], 2)

    def test_anonymous_and_csrf(self):
        with app.test_client() as client:
            self.assertEqual(client.get("/api/community/admin").status_code, 401)
            self.assertEqual(client.get("/api/community/events/1").status_code, 401)
            self.assertEqual(client.post("/api/community/login", json={}).status_code, 403)
            self.assertEqual(client.post("/api/manage/trails", json={}).status_code, 401)
            for url in ("/", "/tools", "/trail/1", "/community/feed", "/assets/community.js"):
                response = client.get(url)
                response.close()
                self.assertEqual(response.status_code, 200)


@unittest.skipUnless(os.getenv("TOUCHGRASS_TEST_DB") == "1", "Requires an isolated database test server")
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = {
            "host": os.getenv("MYSQL_TEST_HOST", "127.0.0.1"),
            "port": int(os.getenv("MYSQL_TEST_PORT", "3306")),
            "user": os.getenv("MYSQL_TEST_USER", "root"),
            "password": os.getenv("MYSQL_TEST_PASSWORD", ""),
        }
        cls.name = "touchgrass_test_" + secrets.token_hex(6)
        cls.conn = mysql.connector.connect(**cls.config, autocommit=True)
        with cls.conn.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE `{cls.name}` CHARACTER SET utf8mb4")
        cls.addClassCleanup(cls.destroy)
        cls.env = patch.dict(os.environ, {**{"MYSQL_" + k.upper(): str(v) for k, v in cls.config.items()},
                                         "MYSQL_DATABASE": cls.name})
        cls.env.start()
        cls.addClassCleanup(cls.env.stop)
        cls.conn.database = cls.name
        cls.execute_script(BASE_SCHEMA)
        with cls.conn.cursor() as cursor:
            cursor.execute("INSERT INTO Parks (park_id,park_name,latitude,longitude) VALUES (1,'Test Park',41,-81)")
            cursor.execute("INSERT INTO Trails VALUES (1,1,'Maple Loop',3),(2,1,'Oak Loop',3.1)")
            cursor.execute("INSERT INTO TrailFeatures (feature_type,odnr_objectid,trail_id,difficulty) "
                           "VALUES ('segment',1,1,'Easy')")
        cls.execute_script(MIGRATION)
        cls.execute_script(MIGRATION)

    @classmethod
    def destroy(cls):
        with cls.conn.cursor() as cursor:
            cursor.execute(f"DROP DATABASE `{cls.name}`")
        cls.conn.close()

    @classmethod
    def execute_script(cls, sql):
        with cls.conn.cursor() as cursor:
            for statement in sql.split(";"):
                if statement.strip():
                    cursor.execute(statement)

    def call(self, client, method, url, payload=None, status=200):
        root = "" if url.startswith("/api/") else "/api/community"
        headers = {}
        if method != "GET":
            headers["X-CSRF-Token"] = client.get("/api/community/session").json["csrf"]
        if isinstance(payload, dict) and "image" in payload:
            response = client.open(root + url, method=method, data=payload, headers=headers)
        else:
            response = client.open(root + url, method=method, json=payload, headers=headers)
        self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:500] if response.status_code != status else "")
        return response

    def register(self, username, email=None):
        client = app.test_client()
        address = email or username + "@example.com"
        with patch("accounts.send_mail", return_value=True) as mail:
            self.call(client, "POST", "/register", {"email": address, "username": username,
                                                   "password": "test-password-for-hikers"}, 201)
            verify = re.search(r"#verify:([\w-]+)", mail.call_args.args[2]).group(1)
        self.call(client, "POST", "/token/verify", {"token": verify})
        self.call(client, "POST", "/token/verify", {"token": verify}, 400)
        return client, self.call(client, "GET", "/session").json["user"]["id"]

    def test_end_to_end(self):
        owner, oid = self.register("maplehiker")
        friend, fid = self.register("oakhiker")
        other, xid = self.register("pinehiker")
        fourth, _ = self.register("ashhiker")
        self.call(other, "POST", "/register", {
            "email": "maplehiker@example.com", "username": "duplicate", "password": "test-password-for-hikers",
        }, 409)
        self.call(other, "GET", "/admin", status=403)
        self.call(other, "POST", "/api/manage/trails", {}, 403)
        self.call(other, "POST", "/login", {"identity": "maplehiker", "password": "incorrect-password"}, 401)
        trails = self.call(owner, "GET", "/api/trails").json["trails"]
        self.assertEqual([t["trail_name"] for t in trails], ["Maple Loop", "Oak Loop"])
        self.assertEqual(self.call(owner, "GET", "/api/trails/1").json["segments"][0]["difficulty"], "Easy")
        self.call(owner, "POST", "/api/advanced/recommend", {"miles": 3})

        image = io.BytesIO()
        Image.new("RGB", (64, 64), "green").save(image, "PNG")
        image.seek(0)
        self.call(owner, "PUT", "/avatar", {"image": (image, "avatar.png")})
        self.assertEqual(self.call(owner, "GET", f"/avatar/{oid}").mimetype, "image/jpeg")
        self.call(owner, "PUT", "/profile", {"display_name": "Maple", "age": "29", "visible_fields": ["display_name"],
                                            "share_favorites": True, "activities": "Hike"})
        public = self.call(other, "GET", f"/profiles/{oid}").json
        self.assertNotIn("email", public)
        self.assertNotIn("age", public["profile"])
        self.call(owner, "PUT", "/favorites/1", {"saved": True})
        self.call(owner, "PUT", "/favorites/1", {"saved": True})
        self.call(owner, "POST", "/logout", {})
        self.call(owner, "POST", "/login", {"identity": "maplehiker", "password": "test-password-for-hikers"})
        self.assertEqual(len(self.call(owner, "GET", "/favorites").json["favorites"]), 1)
        self.assertTrue(self.call(owner, "GET", "/recommendations").json["sections"]["Similar to Your Favorites"])

        nearby = self.call(owner, "POST", "/recommendations", {"lat": 41, "lon": -81}).json["sections"]["Trails Near You"]
        self.assertEqual(nearby[0]["park_distance_miles"], 0)
        self.assertEqual(self.call(friend, "GET", "/people?q=Maple").json["people"][0]["id"], oid)
        self.call(owner, "POST", f"/friends/{fid}/request", {})
        self.call(owner, "POST", f"/friends/{fid}/accept", {}, 409)
        self.assertEqual(self.call(friend, "GET", "/friends").json["incoming"][0]["id"], oid)
        self.call(friend, "POST", f"/friends/{oid}/accept", {})
        self.assertEqual(self.call(friend, "GET", "/friends").json["friends"][0]["id"], oid)

        start = (utcnow() + timedelta(hours=4)).replace(tzinfo=timezone.utc).isoformat()
        body = {"title": "Maple group hike", "trail_id": 1, "visibility": "friends",
                "starts_at": start, "capacity": 1, "approval": True, "meeting_location": "Private lot",
                "instructions": "Meet at the rear entrance", "difficulty": "Easy"}
        eid = self.call(owner, "POST", "/events", body, 201).json["id"]
        event = f"/events/{eid}"
        self.call(other, "GET", event, status=404)
        cover = io.BytesIO()
        Image.new("RGB", (64, 64), "green").save(cover, "PNG")
        cover.seek(0)
        self.call(owner, "PUT", event + "/cover", {"image": (cover, "cover.png")})
        self.assertEqual(self.call(friend, "GET", event + "/cover").mimetype, "image/jpeg")
        self.call(other, "GET", event + "/cover", status=404)
        self.call(other, "POST", event + "/comment", {"body": "Hello"}, 404)
        self.assertEqual(self.call(other, "GET", "/events?view=upcoming&difficulty=easy").json["events"], [])
        self.assertEqual(len(self.call(friend, "GET", "/events?view=friends&difficulty=easy").json["events"]), 1)
        e = self.call(friend, "GET", event).json
        self.assertNotIn("meeting_location", e["details"])
        self.assertNotIn("instructions", e["details"])
        self.call(friend, "POST", event + "/participation", {"action": "join"})
        self.call(owner, "POST", event + "/participation", {"action": "accept", "user_id": fid})
        self.assertEqual(self.call(friend, "GET", event).json["details"]["meeting_location"], "Private lot")
        self.call(friend, "POST", event + "/comment", {"body": "Looking forward to it."}, 201)
        self.call(friend, "PUT", event + "/like", {"liked": True})
        self.call(friend, "POST", event + "/participation", {"action": "withdraw"})
        self.assertNotIn("meeting_location", self.call(friend, "GET", event).json["details"])
        self.call(friend, "POST", f"/friends/{oid}/block", {})
        self.call(friend, "GET", event, status=404)
        self.call(friend, "POST", f"/friends/{oid}/unblock", {})
        self.call(friend, "GET", event, status=404)

        body.update(visibility="public", approval=False)
        pid = self.call(owner, "POST", "/events", body, 201).json["id"]
        public_event = f"/events/{pid}"
        self.assertEqual(len(self.call(other, "GET", "/events?view=public").json["events"]), 1)
        # Race two members for the last slot using separate clients and sessions.
        def join(client):
            headers = {"X-CSRF-Token": client.get("/api/community/session").json["csrf"]}
            return client.post("/api/community" + public_event + "/participation",
                               json={"action": "join"}, headers=headers).status_code
        with ThreadPoolExecutor(2) as workers:
            self.assertEqual(sorted(workers.map(join, [other, fourth])), [200, 409])
        self.assertEqual(self.call(owner, "GET", public_event).json["accepted_count"], 1)
        result = app.test_cli_runner().invoke(args=["send-reminders"])
        self.assertEqual(result.exit_code, 0, repr(result.exception))
        result = app.test_cli_runner().invoke(args=["send-reminders"])
        self.assertEqual(result.exit_code, 0, repr(result.exception))
        self.assertEqual(sum(n["kind"] == "reminder" for n in
                             self.call(owner, "GET", "/notifications").json["notifications"]), 2)
        self.call(owner, "POST", public_event + "/state", {"state": "cancelled"})
        self.assertEqual(self.call(other, "GET", public_event).json["state"], "cancelled")
        report_id = self.call(other, "POST", "/reports", {
            "kind": "event", "target": pid, "reason": "Test report",
        }, 201)
        self.assertIsNotNone(report_id)
        self.call(friend, "POST", "/notifications/read", {"id": None})
        self.assertEqual(self.call(friend, "GET", "/session").json["user"]["unread"], 0)

        with patch("accounts.send_mail", return_value=True) as mail:
            self.call(other, "POST", "/forgot", {"email": "pinehiker@example.com"})
            reset = re.search(r"#reset:([\w-]+)", mail.call_args.args[2]).group(1)
        self.call(other, "POST", "/token/reset", {"token": reset, "password": "new-secure-test-password"})
        self.assertIsNone(self.call(other, "GET", "/session").json["user"])
        self.call(other, "POST", "/login", {"identity": "pinehiker", "password": "new-secure-test-password"})
        self.call(other, "DELETE", "/account", {"current_password": "new-secure-test-password"})
        self.assertIsNone(self.call(other, "GET", "/session").json["user"])
        self.call(owner, "PUT", "/favorites/1", {"saved": False})
        self.assertFalse(self.call(owner, "GET", "/favorites").json["favorites"])

        runner = app.test_cli_runner()
        args = ["create-admin", "--username", "trailadmin", "--email", "admin@example.com"]
        result = runner.invoke(args=args, input="admin-test-password\nadmin-test-password\n")
        self.assertEqual(result.exit_code, 0, repr(result.exception))
        staff = app.test_client()
        self.call(staff, "POST", "/login", {"identity": "trailadmin", "password": "admin-test-password", "admin": True})
        stats = self.call(staff, "GET", "/admin").json["stats"]
        self.assertEqual(stats["trails"], 2)
        self.call(staff, "GET", "/admin/users")
        self.call(staff, "GET", "/admin/events")
        reports = self.call(staff, "GET", "/admin/reports").json["rows"]
        self.call(staff, "GET", "/admin/reports/" + str(reports[0]["id"]))
        self.call(staff, "POST", "/admin/reports/" + str(reports[0]["id"]), {"action": "resolve"})
        self.call(staff, "POST", f"/admin/users/{fid}", {"action": "suspend"})
        self.assertIsNone(self.call(friend, "GET", "/session").json["user"])
        self.call(staff, "POST", f"/admin/users/{fid}", {"action": "reactivate"})
        self.call(staff, "PUT", "/admin/settings/announcement", {"value": "Trail news", "broadcast": True})
        self.assertEqual(self.call(owner, "GET", "/site").json["settings"]["announcement"], "Trail news")
        self.call(staff, "PUT", "/admin/trails/1", {"trail_name": "Maple loop", "park_id": 1, "length_miles": 3,
                                                    "archived": True})
        self.call(staff, "GET", "/api/trails/1", status=404)
        self.assertEqual(self.call(staff, "GET", public_event).json["trail_id"], 1)
        self.assertGreater(len(self.call(staff, "GET", "/admin/audit").json["rows"]), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
