import argparse
import json
from pathlib import Path

from db import connect

DEFAULT_DATA_FILE = Path(__file__).with_name("ohio_trailheads.geojson")


def normalized(value):
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().casefold()


def main():
    parser = argparse.ArgumentParser(
        description="Import ODNR Ohio trailhead points into TrailFeatures."
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=DEFAULT_DATA_FILE,
        help=f"GeoJSON input file (default: {DEFAULT_DATA_FILE})",
    )
    args = parser.parse_args()

    with args.data_file.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if data.get("type") != "FeatureCollection":
        raise ValueError("Input must be a GeoJSON FeatureCollection.")

    features = data.get("features", [])
    connection = connect()
    cursor = connection.cursor()

    try:
        # Add parks referenced by the trailhead source when they are not
        # already present. Rows without an ODNR park code remain unassigned.
        for feature in features:
            properties = feature.get("properties") or {}
            park_code = properties.get("LANDS_NAME")
            if not isinstance(park_code, str) or not park_code.strip():
                continue

            park_name = properties.get("PARK_NAME")
            if not isinstance(park_name, str) or not park_name.strip():
                park_name = park_code.strip()

            cursor.execute(
                """
                INSERT INTO Parks (park_code, park_name)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE
                    park_name = CASE
                        WHEN VALUES(park_name) IS NULL OR VALUES(park_name) = ''
                            THEN park_name
                        ELSE VALUES(park_name)
                    END
                """,
                (park_code.strip(), park_name.strip()),
            )

        cursor.execute("SELECT park_id, park_code, park_name FROM Parks")
        parks_by_code = {}
        parks_by_name = {}
        for park_id, park_code, park_name in cursor.fetchall():
            code_key = normalized(park_code)
            name_key = normalized(park_name)
            if code_key:
                parks_by_code[code_key] = park_id
            if name_key:
                parks_by_name[name_key] = park_id

        rows = []
        unmatched_park = 0
        skipped = 0

        for feature in features:
            properties = feature.get("properties") or {}
            geometry = feature.get("geometry") or {}
            coordinates = geometry.get("coordinates")
            object_id = properties.get("OBJECTID")

            if geometry.get("type") != "Point" or not isinstance(coordinates, list) or len(coordinates) < 2:
                skipped += 1
                continue
            if object_id is None:
                skipped += 1
                continue

            longitude, latitude = coordinates[:2]
            try:
                longitude = float(longitude)
                latitude = float(latitude)
                object_id = int(object_id)
            except (TypeError, ValueError):
                skipped += 1
                continue

            if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
                skipped += 1
                continue

            park_code = normalized(properties.get("LANDS_NAME"))
            park_name = normalized(properties.get("PARK_NAME"))
            park_id = parks_by_code.get(park_code) if park_code else None
            if park_id is None and park_name:
                park_id = parks_by_name.get(park_name)
            if park_id is None and park_code:
                park_id = parks_by_name.get(park_code)
            if park_id is None:
                unmatched_park += 1

            feature_name = properties.get("POI_NAME")
            if not isinstance(feature_name, str) or not feature_name.strip():
                feature_name = properties.get("Type")
            if not isinstance(feature_name, str) or not feature_name.strip():
                feature_name = "Trailhead"

            rows.append((
                object_id,
                park_id,
                feature_name.strip(),
                latitude,
                longitude,
            ))

        cursor.executemany(
            """
            INSERT INTO TrailFeatures (
                feature_type,
                odnr_objectid,
                park_id,
                feature_name,
                latitude,
                longitude
            )
            VALUES ('trailhead', %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                park_id = VALUES(park_id),
                feature_name = VALUES(feature_name),
                latitude = VALUES(latitude),
                longitude = VALUES(longitude)
            """,
            rows,
        )
        connection.commit()

        cursor.execute(
            "SELECT COUNT(*) FROM TrailFeatures WHERE feature_type = 'trailhead'"
        )
        total_trailheads = cursor.fetchone()[0]

        print(f"Trailhead features processed: {len(rows)}")
        print(f"Trailhead features without a matched park: {unmatched_park}")
        print(f"Invalid or skipped GeoJSON features: {skipped}")
        print(f"Trailhead features in database: {total_trailheads}")

    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    main()
