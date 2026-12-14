import os
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv
from flask import g

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def connect():
    connection = mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "localhost"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD"),
        database=os.getenv("MYSQL_DATABASE", "touchgrass_ohio_v2"),
        time_zone="+00:00",
    )
    connection.autocommit = True
    with connection.cursor() as cursor:
        cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
    connection.autocommit = False
    return connection


def query(sql, params=(), *, one=False, write=False):
    if "community_db" not in g:
        g.community_db = connect()
    with g.community_db.cursor(dictionary=True) as cursor:
        cursor.execute(sql, params)
        if write:
            return cursor.lastrowid
        return cursor.fetchone() if one else cursor.fetchall()


def commit():
    if "community_db" in g:
        g.community_db.commit()
