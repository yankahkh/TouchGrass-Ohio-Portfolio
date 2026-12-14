"""Local maintenance commands. Bootstrap only when no administrator exists."""
import os
import re

import click
from flask import g
from mysql.connector import IntegrityError
from werkzeug.security import generate_password_hash

from accounts import EMAIL_PATTERN
from community import audit, commit, query, send_mail


def register_commands(app):
    @app.cli.command("create-admin")
    @click.option("--email", prompt=True)
    @click.option("--username", prompt=True)
    @click.password_option()
    def create_admin(email, username, password):
        email, username = email.strip().lower(), username.strip().lower()
        if (len(email) > 254 or not EMAIL_PATTERN.fullmatch(email)
                or not re.fullmatch(r"[a-z0-9_]{3,32}", username) or not 12 <= len(password) <= 128):
            raise click.ClickException("Enter a valid email, 3–32 character username and 12–128 character password.")
        lock = "touchgrass-bootstrap:" + os.getenv("MYSQL_DATABASE", "touchgrass_ohio_v2")[:40]
        if query("SELECT GET_LOCK(%s,10) AS locked", (lock,), one=True)["locked"] != 1:
            raise click.ClickException("Another bootstrap process is running.")
        try:
            if query("SELECT 1 FROM users WHERE role='admin' LIMIT 1", one=True):
                raise click.ClickException("An administrator already exists. Use the dashboard to assign roles.")
            try:
                uid = query(
                    "INSERT INTO users (email,username,password_hash,verified,role,profile) "
                    "VALUES (%s,%s,%s,TRUE,'admin','{}')",
                    (email, username, generate_password_hash(password)), write=True,
                )
            except IntegrityError:
                raise click.ClickException("That email or username is already registered.") from None
            audit(uid, "bootstrap", uid)
            commit()
        finally:
            query("SELECT RELEASE_LOCK(%s)", (lock,), one=True)
        click.echo("Administrator created. Sign in at /community/admin.")

    @app.cli.command("verify-user")
    @click.argument("email")
    def verify_user(email):
        user = query("SELECT id FROM users WHERE email=%s FOR UPDATE", (email.lower(),), one=True)
        if not user:
            raise click.ClickException("Account does not exist.")
        query("UPDATE users SET verified=TRUE WHERE id=%s", (user["id"],), write=True)
        query("DELETE FROM account_tokens WHERE user_id=%s AND purpose='verify'", (user["id"],), write=True)
        audit(None, "operator_verify", user["id"])
        commit()
        click.echo("Account verified by database operator.")

    @app.cli.command("send-reminders")
    def send_reminders():
        from hikes import reminders
        reminders()
        for mail in getattr(g, "outbox", []):
            send_mail(*mail)
        click.echo("Hike reminders processed.")

    @app.cli.command("prune-rate-limits")
    def prune_rate_limits():
        import time
        query("DELETE FROM rate_limits WHERE expires_at<%s", (int(time.time()),), write=True)
        commit()
        click.echo("Expired rate-limit buckets removed.")
