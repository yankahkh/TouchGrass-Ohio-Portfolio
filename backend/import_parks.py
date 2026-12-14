import json
from pathlib import Path

from db import connect

DATA_FILE = (
    Path(__file__).resolve().parent.parent
    / "database"
    / "odnr_trails_complete.json"
)

with open(DATA_FILE, "r", encoding="utf-8") as file:
    data = json.load(file)

park_codes = sorted({
    feature["attributes"]["LANDS_NAME"].strip()
    for feature in data["features"]
    if isinstance(feature["attributes"].get("LANDS_NAME"), str)
    and feature["attributes"]["LANDS_NAME"].strip()
})

connection = connect()

cursor = connection.cursor()

try:
    for park_code in park_codes:
        cursor.execute(
            """
            INSERT INTO Parks (park_code, park_name)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE park_code = VALUES(park_code)
            """,
            (park_code, park_code)
        )

    connection.commit()

    cursor.execute("SELECT COUNT(*) FROM Parks")
    total_parks = cursor.fetchone()[0]

    print(f"Unique park codes in dataset: {len(park_codes)}")
    print(f"Total parks in database: {total_parks}")

finally:
    cursor.close()
    connection.close()