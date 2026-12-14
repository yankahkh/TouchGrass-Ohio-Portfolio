import json
from collections import defaultdict
from pathlib import Path

from db import connect

DATA_FILE = (
    Path(__file__).resolve().parent.parent
    / "database"
    / "odnr_trails_complete.json"
)

with open(DATA_FILE, "r", encoding="utf-8") as file:
    data = json.load(file)

records = [feature["attributes"] for feature in data["features"]]

# Group records by trail name and park code.
trail_groups = defaultdict(list)

for record in records:
    trail_name = record.get("TRAIL_NAME")
    park_code = record.get("LANDS_NAME")

    if not isinstance(trail_name, str) or not trail_name.strip():
        continue

    trail_name = trail_name.strip()

    if isinstance(park_code, str) and park_code.strip():
        park_code = park_code.strip()
    else:
        park_code = None

    trail_groups[(trail_name, park_code)].append(record)

print("\nTRAIL GROUP NORMALIZATION CHECK")
print("-" * 50)

raw_groups = set()

for record in records:
    name = record.get("TRAIL_NAME")
    park = record.get("LANDS_NAME")

    if not isinstance(name, str) or not name.strip():
        continue

    raw_groups.add((name, park))

normalized_groups = defaultdict(set)

for name, park in raw_groups:
    normalized_name = name.strip()
    normalized_park = (
        park.strip()
        if isinstance(park, str) and park.strip()
        else None
    )

    normalized_groups[
        (normalized_name, normalized_park)
    ].add((name, park))

merged_groups = {
    key: originals
    for key, originals in normalized_groups.items()
    if len(originals) > 1
}

print(f"Raw trail groups: {len(raw_groups)}")
print(f"Normalized trail groups: {len(normalized_groups)}")
print(f"Groups merged by normalization: {len(raw_groups) - len(normalized_groups)}")

for key, originals in merged_groups.items():
    print(f"\nNormalized: {key}")
    for original in sorted(originals, key=str):
        print(f"  Original: {original}")

print("\nCASE-INSENSITIVE TRAIL NAME CHECK")
print("-" * 50)

case_groups = defaultdict(list)

for trail_name, park_code in trail_groups:
    key = (
        trail_name.casefold(),
        park_code.casefold() if park_code else None
    )

    case_groups[key].append((trail_name, park_code))

collisions = {
    key: names
    for key, names in case_groups.items()
    if len(names) > 1
}

print(f"Case-insensitive collisions: {len(collisions)}")

for key, names in collisions.items():
    print("\nPotential collision:")
    for name, park in names:
        print(f"  {name!r} | {park!r}")

connection = connect()

cursor = connection.cursor()

try:
    cursor.execute("SELECT park_code, park_id FROM Parks")
    park_ids = dict(cursor.fetchall())

    conflicting_lengths = []

    for (trail_name, park_code), group in trail_groups.items():
        park_id = park_ids.get(park_code)

        lengths = {
            round(float(record["Total_Length"]), 6)
            for record in group
            if record.get("Total_Length") not in (None, "")
        }

        if len(lengths) == 1:
            length_miles = next(iter(lengths))
        else:
            length_miles = None

            if len(lengths) > 1:
                conflicting_lengths.append((trail_name, park_code))

        # Check for an existing trail, including NULL park IDs.
        cursor.execute(
            """
            SELECT trail_id
            FROM Trails
            WHERE trail_name = %s
              AND park_id <=> %s
            """,
            (trail_name, park_id)
        )

        existing = cursor.fetchone()

        if existing:
            cursor.execute(
                """
                UPDATE Trails
                SET length_miles = %s
                WHERE trail_id = %s
                """,
                (length_miles, existing[0])
            )
        else:
            cursor.execute(
                """
                INSERT INTO Trails
                    (park_id, trail_name, length_miles)
                VALUES (%s, %s, %s)
                """,
                (park_id, trail_name, length_miles)
            )

    connection.commit()

    print("\nMISSING TRAIL GROUP CHECK")
    print("-" * 50)

    cursor.execute("""
        SELECT t.trail_name, p.park_code
        FROM Trails AS t
        LEFT JOIN Parks AS p
            ON t.park_id = p.park_id
    """)

    database_groups = set(cursor.fetchall())

    source_groups = set(trail_groups.keys())

    missing_groups = source_groups - database_groups

    print(f"Source trail groups: {len(source_groups)}")
    print(f"Database trail groups: {len(database_groups)}")
    print(f"Exact unmatched groups: {len(missing_groups)}")

    for trail_name, park_code in sorted(
        missing_groups,
        key=lambda item: (str(item[1]), str(item[0]))
    ):
        print(f"  {trail_name!r} | {park_code!r}")

    cursor.execute("SELECT COUNT(*) FROM Trails")
    total_trails = cursor.fetchone()[0]

    print(f"Trail groups processed: {len(trail_groups)}")
    print(f"Total trails in database: {total_trails}")
    print(f"Trails with conflicting total lengths: {len(conflicting_lengths)}")

    for trail_name, park_code in conflicting_lengths[:10]:
        print(f"  {trail_name} | {park_code}")

finally:
    cursor.close()
    connection.close()