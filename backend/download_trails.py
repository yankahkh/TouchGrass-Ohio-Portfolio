import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

API_URL = (
    "https://gis2.ohiodnr.gov/arcgis/rest/services/"
    "OIT_Services/Trails_WayPoints_POI/MapServer/2/query"
)

OUTPUT_FILE = (
    Path(__file__).resolve().parent.parent
    / "database"
    / "odnr_trails_complete.json"
)

all_features = []
offset = 0
batch_size = 100

while True:
    parameters = {
        "where": "1=1",
        "outFields": "*",
        "returnGeometry": "false",
        "resultOffset": offset,
        "resultRecordCount": batch_size,
        "orderByFields": "OBJECTID ASC",
        "f": "json",
    }

    url = API_URL + "?" + urlencode(parameters)

    with urlopen(url, timeout=60) as response:
        data = json.load(response)

    if "error" in data:
        raise RuntimeError(f"ODNR API error: {data['error']}")

    features = data.get("features", [])

    all_features.extend(features)

    print(f"Downloaded {len(all_features)} records")

    if len(features) < batch_size:
        break

    offset += batch_size

OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

with OUTPUT_FILE.open("w", encoding="utf-8") as file:
    json.dump({"features": all_features}, file, indent=2)

print(f"\nTotal downloaded: {len(all_features)}")
print(f"Saved to: {OUTPUT_FILE}")