"""Check the packaged application using the sample dataset."""
import json
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080").rstrip("/")
headers = {"Host": sys.argv[2]} if len(sys.argv) > 2 else {}


def get(path):
    return urlopen(Request(base + path, headers=headers), timeout=10)


with get("/") as response:
    html = response.read().decode()
    assert "Point Locator" in html
assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
assert any(path.endswith(".js") for path in assets)
assert any(path.endswith(".css") for path in assets)
for path in assets:
    with get(path) as response:
        assert response.read()
        assert ("javascript" if path.endswith(".js") else "text/css") in response.headers["Content-Type"]
for path in ["/config.json", "/not-a-client-route", "/assets/missing.js"]:
    try:
        get(path)
    except HTTPError as error:
        assert error.code == 404
    else:
        raise AssertionError(f"Missing resource unexpectedly served: {path}")
for status in ["live", "ready"]:
    with get("/health/" + status) as response:
        assert json.load(response) == {"status": status}
for path in ["/docs", "/redoc"]:
    with get(path) as response:
        assert response.status == 200
with get("/openapi.json") as response:
    assert "/api/v1/locations/query" in json.load(response)["paths"]
for query, expected in [
    ("x=11&y=11&z=11", {"outcome": "FLOOR_FOUND", "building": "Office building", "floor": "Floor 3"}),
    ("x=11&y=11&z=2.8", {"outcome": "BUILDING_FOUND", "building": "Office building", "floor": None, "reason": "NO_FLOOR_AT_LOCATION"}),
    ("x=0&y=0&z=0", {"outcome": "NO_BUILDING", "building": None, "floor": None, "reason": "OUTSIDE_BUILDINGS"}),
]:
    with get("/api/v1/locations/query?" + query) as response:
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers.get("X-Request-ID") is None
        assert json.load(response) == expected
for query, field in [
    ("x=invalid&y=0&z=0", "x"),
    ("x=11&y=11&z=11&fah=1hf", "fah"),
]:
    try:
        get("/api/v1/locations/query?" + query)
    except HTTPError as error:
        assert error.code == 422
        assert json.load(error)["detail"][0]["loc"] == ["query", field]
    else:
        raise AssertionError("Invalid query parameters were accepted")
try:
    urlopen(Request(base + "/health/ready", headers={"Host": "unlisted.example.invalid"}), timeout=10)
except HTTPError as error:
    assert error.code == 400
else:
    raise AssertionError("Unlisted host was accepted")
print("Packaged static assets, API, health, docs, missing routes, validation, and host filtering passed.")
