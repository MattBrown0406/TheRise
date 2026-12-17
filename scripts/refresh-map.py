"""Rebuild the bundled offline map from Census TIGER/Line and OSMB.
Run in a venv with pyshp 2.3.1 and shapely 2. Pass a local cache directory.
"""
import datetime
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import shapefile
from shapely.geometry import box, shape

root = Path(__file__).resolve().parents[1]
cache = Path(sys.argv[1])
cache.mkdir(exist_ok=True, parents=True)
bounds = box(-122.22, 43.32, -120.12, 45.50)
counties = ["41017", "41013", "41031", "41065", "41035", "41043", "41039", "41005", "41047"]
region = {
    "Deschutes River (Upper)": "upper-deschutes",
    "Deschutes River (Middle)": "middle-deschutes",
    "Deschutes River (Lower)": "lower-deschutes",
    "Little Deschutes River": "little-deschutes",
    "Lake Billy Chinook": "lake-billy-chinook", "Lake Simtustus": "simtustus",
    "Elk Lake (Deschutes)": "elk-lake", "Devils Lake (Deschutes)": "devils",
    "Clear Lake (Linn)": "clear-lake", "Sparks Lake": "spark-lake", "Olallie Lake": "ollalie",
    "Antelope Flat Reservoir": "antelope-flat",
}
for name in ("Prineville Reservoir", "Ochoco Reservoir", "Crane Prairie Reservoir",
             "Wickiup Reservoir", "Haystack Reservoir", "East Lake", "Odell Lake",
             "Cultus Lake", "Little Cultus Lake", "Crescent Lake", "Suttle Lake", "Todd Lake",
             "Paulina Lake", "Davis Lake", "Three Creek Lake", "Lava Lake", "Little Lava Lake",
             "Hosmer Lake", "Big Lake", "South Twin Lake", "North Twin Lake", "Scout Lake", "Walton Lake"):
    region[name] = name.lower().replace(" ", "-")
for name in ("Crane Prairie", "Wickiup", "Haystack", "Cultus", "Little Cultus", "Suttle",
             "Paulina", "Davis", "Three Creek", "Lava", "Little Lava", "Hosmer", "South Twin", "North Twin", "Walton"):
    region[name + (" Reservoir" if name in ("Crane Prairie", "Wickiup", "Haystack") else " Lake")] = name.lower().replace(" ", "-")


def ramps():
    endpoint = "https://services.arcgis.com/uUvqNMGPm7axC2dD/arcgis/rest/services/Boating_Access_Sites_OA/FeatureServer/0/query"
    query = dict(where="1=1", geometry="-122.65,43.1,-120.3,45.75", inSR=4326,
                 geometryType="esriGeometryEnvelope", spatialRel="esriSpatialRelIntersects",
                 outFields="name,waterway_name,county,manager,owner,public_display,PARKING,facility_type,oa_status,operating_dates",
                 outSR=4326, f="geojson")
    with urllib.request.urlopen(endpoint + "?" + urllib.parse.urlencode(query), timeout=60) as response:
        result = json.load(response)
    if result.get("exceededTransferLimit") or result.get("properties", {}).get("exceededTransferLimit"):
        raise ValueError("OSMB results truncated")
    sites = {}
    for feature in result["features"]:
        p = feature["properties"]
        key = region.get(p["waterway_name"])
        if not key or p["public_display"] != "Yes" or p["facility_type"] != "Boat Ramp":
            continue
        if not p["owner"] or p["owner"] == "Private" or "Tribes" in p["owner"]:
            continue
        lon, lat = feature["geometry"]["coordinates"][:2]
        if key == "lower-deschutes" and lat > 45.18:  # end at Maupin
            continue
        sites.setdefault(key, []).append(dict(name=p["name"], lat=round(lat, 6), lon=round(lon, 6),
            parking=p["PARKING"], status=p["oa_status"], dates=p["operating_dates"]))
    if len(sites) < 20:
        raise ValueError("Unexpectedly few waters in OSMB result")
    return {key: sorted(rows, key=lambda r: r["name"]) for key, rows in sorted(sites.items())}


def path_for(geometry):
    if geometry.is_empty:
        return ""
    if hasattr(geometry, "geoms"):
        return "".join(path_for(g) for g in geometry.geoms)
    if geometry.geom_type == "Polygon":
        return path_for(geometry.exterior) + "Z" + "".join(path_for(r) + "Z" for r in geometry.interiors)
    if geometry.geom_type not in ("LineString", "LinearRing"):
        return ""
    points = [(round((x + 122.22) * 7200), round((45.5 - y) * 10000)) for x, y in geometry.coords]
    return "M" + " ".join(f"{x},{y}" for x, y in points)


def paths(layer):
    output = []
    for area in (["41"] if layer == "PRISECROADS" else counties):
        file = cache / f"tl_2025_{area}_{layer.lower()}.zip"
        if not file.exists():
            urllib.request.urlretrieve(f"https://www2.census.gov/geo/tiger/TIGER2025/{layer}/{file.name}", file)
        with shapefile.Reader(str(file)) as reader:
            for record in reader.iterShapeRecords(bbox=bounds.bounds):
                name = record.record["FULLNAME"]
                if layer == "LINEARWATER" and not re.search(r" Riv$|^(Whychus|Squaw|Tumalo|Crescent|Paulina|Bridge|Ochoco) Crk$", name):
                    continue
                if layer == "AREAWATER" and (not name or record.record["AWATER"] < 40000):
                    continue
                if layer == "PRISECROADS" and record.record["RTTYP"] not in ("U", "S", "I"):
                    continue
                geom = shape(record.shape.__geo_interface__).intersection(bounds)
                output.append(path_for(geom.simplify(.0008 if layer == "PRISECROADS" else .00045)))
    return "".join(output)


data = dict(checked=datetime.date.today().isoformat(), sites=ramps(),
            roads=paths("PRISECROADS"), rivers=paths("LINEARWATER"), lakes=paths("AREAWATER"))
app = root / "the-rise-app.html"
html = app.read_text()
blob = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
html, count = re.subn(r"^    const offlineMap = .*;$", lambda _: f"    const offlineMap = {blob};", html, flags=re.M)
assert count == 1 and all(f'"{key}"' in html.split("const offlineMap")[0] for key in data["sites"])
app.write_text(html)
(root / "ios/TheRise/TheRise/Web" / app.name).write_text(html)
print(len(blob), "bytes,", sum(map(len, data["sites"].values())), "ramps,", len(data["sites"]), "waters")
