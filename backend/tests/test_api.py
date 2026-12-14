import json
import os
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from building_location.api.app import create_app
from building_location.api.settings import Settings
from building_location.application.location import DatasetInvariantError
from building_location.infrastructure.dataset import DatasetError, load_dataset

FIXTURES = Path(__file__).parent / "fixtures"
QUERY = "/api/v1/locations/query"


def make_app(dataset="example_data.json", **settings):
    return create_app(Settings(dataset_path=FIXTURES / dataset, **settings))


def client(app):
    return TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


class ApiTests(unittest.TestCase):
    def assert_error(self, response, status):
        self.assertEqual(response.status_code, status, response.text)
        self.assertIn("detail", response.json())
        self.assertNotIn("x-request-id", response.headers)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_all_query_fixtures_through_http(self):
        cases = json.loads((FIXTURES / "query_cases.json").read_text())
        with ExitStack() as stack:
            clients = {name: stack.enter_context(client(make_app(name))) for name in {c["dataset"] for c in cases}}
            for case in cases:
                with self.subTest(case=case["name"]):
                    response = clients[case["dataset"]].get(QUERY, params=dict(zip("xyz", case["point"])))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), case["expected"])
                    self.assertEqual(response.headers["cache-control"], "no-store")
                    self.assertNotIn("x-request-id", response.headers)

    def test_required_finite_query_parameters(self):
        app = make_app()
        with client(app) as session, patch.object(app.state.location_service, "locate") as locate:
            for axis in "xyz":
                for value in [None, "", "NaN", "nan", "Infinity", "+inf", "-inf", "1e9999", "-1e9999", "true", "null", "0x10", " "]:
                    params = dict.fromkeys("xyz", "11")
                    if value is None:
                        del params[axis]
                    else:
                        params[axis] = value
                    with self.subTest(axis=axis, value=value):
                        response = session.get(QUERY, params=params)
                        self.assert_error(response, 422)
                        self.assertEqual(response.json()["detail"][0]["loc"], ["query", axis])
            locate.assert_not_called()

    def test_unknown_query_parameters_are_rejected_before_lookup(self):
        app = make_app()
        with client(app) as session, patch.object(app.state.location_service, "locate") as locate:
            for extra in [{"fah": "1hf"}, {"extra": ""}, {"extra": "a" * 5000}, {"fah": "1hf", "other": "1"}]:
                with self.subTest(parameters=list(extra)):
                    response = session.get(QUERY, params=dict.fromkeys("xyz", "11") | extra)
                    self.assert_error(response, 422)
                    errors = response.json()["detail"]
                    self.assertEqual({tuple(error["loc"]) for error in errors}, {("query", key) for key in extra})
                    self.assertTrue(all(error["type"] == "extra_forbidden" for error in errors))
            locate.assert_not_called()

    def test_framework_repeated_parameters_and_get_body_behavior(self):
        with client(make_app()) as session:
            response = session.get(QUERY + "?x=0&x=11&y=11&z=11")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["floor"], "Floor 3")
            response = session.request("GET", QUERY + "?x=11&y=11&z=11", content=b'not JSON')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["floor"], "Floor 3")

    def test_scientific_notation_signs_and_negatives(self):
        with client(make_app()) as session:
            response = session.get(QUERY, params={"x": "+1.1e+1", "y": "11.0", "z": "1.1E1"})
            self.assertEqual(response.json()["floor"], "Floor 3")
            response = session.get(QUERY, params={"x": "11", "y": "11", "z": "-1.5"})
            self.assertEqual(response.json()["floor"], "Floor -1")

    def test_framework_not_found_and_method_responses(self):
        with client(make_app()) as session:
            response = session.post(QUERY, json={"x": 11, "y": 11, "z": 11})
            self.assert_error(response, 405)
            self.assertEqual(response.json(), {"detail": "Method Not Allowed"})
            self.assertIn("GET", response.headers["allow"])
            response = session.get("/missing")
            self.assert_error(response, 404)
            self.assertEqual(response.json(), {"detail": "Not Found"})

    def test_health_lifecycle_and_empty_dataset(self):
        app = make_app("empty.json")
        # Without a lifespan context, no dataset is loaded.
        with client(app) as started:
            self.assertEqual(started.get("/health/live").json(), {"status": "live"})
            self.assertEqual(started.get("/health/ready").json(), {"status": "ready"})
            self.assertEqual(started.get(QUERY + "?x=0&y=0&z=0").json()["reason"], "EMPTY_DATASET")
        self.assertIsNone(app.state.location_service)
        unstarted = client(app)
        self.assert_error(unstarted.get("/health/ready"), 503)
        self.assert_error(unstarted.get(QUERY + "?x=0&y=0&z=0"), 503)
        unstarted.close()

    def test_dataset_is_loaded_once_and_startup_failures_abort(self):
        with patch("building_location.api.app.load_dataset", wraps=load_dataset) as load:
            with client(make_app()) as session:
                for _ in range(3):
                    self.assertEqual(session.get(QUERY + "?x=11&y=11&z=11").status_code, 200)
            self.assertEqual(load.call_count, 1)
        for name in ["touching_floors.json", "missing.json"]:
            app = make_app(name)
            with self.subTest(name=name), self.assertRaises(DatasetError):
                with client(app):
                    self.fail("Invalid dataset must not start")
            self.assertIsNone(app.state.location_service)

    def test_unexpected_errors_return_generic_responses(self):
        app = make_app()
        with client(app) as session:
            for exception in [RuntimeError("secret /private/path"), DatasetInvariantError("secret dataset details")]:
                with patch.object(app.state.location_service, "locate", side_effect=exception):
                    response = session.get(QUERY + "?x=11&y=11&z=11")
                self.assert_error(response, 500)
                self.assertEqual(response.json(), {"detail": "An internal error occurred."})
                self.assertNotIn("secret", response.text)

    def test_invalid_service_result_is_not_serialized(self):
        app = make_app()
        with client(app) as session, patch.object(app.state.location_service, "locate", return_value={"outcome": "FLOOR_FOUND", "building": None}):
            self.assert_error(session.get(QUERY + "?x=11&y=11&z=11"), 500)

    def test_health_requests_do_not_emit_flow_logs(self):
        with client(make_app()) as session, self.assertNoLogs("building_location", level="INFO"):
            session.get("/health/live")
            session.get("/health/ready")
            session.get("/assets/missing.js")

    def test_allowed_hosts_and_explicit_cors(self):
        with client(make_app(allowed_origins=("https://frontend.example",))) as session:
            self.assertEqual(session.get("/health/live", headers={"Host": "evil.example"}).status_code, 400)
            allowed = session.get(QUERY + "?x=11&y=11&z=11", headers={"Origin": "https://frontend.example"})
            self.assertEqual(allowed.headers["access-control-allow-origin"], "https://frontend.example")
            denied = session.get(QUERY + "?x=11&y=11&z=11", headers={"Origin": "https://other.example"})
            self.assertNotIn("access-control-allow-origin", denied.headers)

    def test_internal_error_keeps_cors_headers_for_allowed_frontend(self):
        app = make_app(allowed_origins=("https://frontend.example",))
        with client(app) as session, patch("building_location.api.app.LocationService.locate", side_effect=RuntimeError("lookup failed")):
            for origin in ["https://frontend.example", "https://other.example"]:
                with self.subTest(origin=origin):
                    response = session.get(QUERY + "?x=11&y=11&z=11", headers={"Origin": origin})
                    self.assert_error(response, 500)
                    if origin == "https://frontend.example":
                        self.assertEqual(response.headers["access-control-allow-origin"], origin)
                        self.assertIn("Origin", response.headers["vary"])
                    else:
                        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_live_openapi_matches_export(self):
        with client(make_app()) as session:
            schema = session.get("/openapi.json").json()
        saved = json.loads((FIXTURES.parents[2] / "contracts/openapi.json").read_text())
        self.assertEqual(schema, saved)
        self.assertIn("/health/ready", schema["paths"])

    def test_environment_settings_fail_clearly(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "DATASET_PATH"):
            create_app()
        with patch.dict(os.environ, {"DATASET_PATH": str(FIXTURES / "empty.json"), "DATASET_MAX_BUILDINGS": "0"}, clear=True), self.assertRaises(ValueError):
            create_app()

    def test_backend_only_does_not_require_frontend_assets(self):
        with client(make_app()) as session:
            self.assert_error(session.get("/"), 404)
            self.assertEqual(session.get("/docs").status_code, 200)
            self.assertEqual(session.get(QUERY + "?x=11&y=11&z=11").json()["floor"], "Floor 3")

    def test_static_files_and_route_precedence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            (root / "index.html").write_text("<h1>Test frontend</h1>")
            (root / "assets/app.js").write_text("console.log('test');")
            (root / "assets/app.css").write_text("body { color: black; }")
            for route in ["docs", "redoc", "openapi.json", "health/live", "health/ready", "api/v1/locations/query"]:
                target = root / route
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("SHADOWED")
            env = {"DATASET_PATH": str(FIXTURES / "example_data.json"), "STATIC_DIR": directory}
            with patch.dict(os.environ, env, clear=True), client(create_app()) as session:
                self.assertIn("Test frontend", session.get("/").text)
                for asset, mime in [("app.js", "javascript"), ("app.css", "text/css")]:
                    response = session.get("/assets/" + asset)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(mime, response.headers["content-type"])
                    self.assertEqual(response.headers["cache-control"], "no-store")
                for route in ["/missing-route", "/assets/missing.js", "/config.json"]:
                    self.assert_error(session.get(route), 404)
                for route in ["/docs", "/redoc", "/openapi.json", "/health/live", "/health/ready", QUERY + "?x=11&y=11&z=11"]:
                    response = session.get(route)
                    self.assertEqual(response.status_code, 200)
                    self.assertNotIn("SHADOWED", response.text)
                self.assertEqual(session.get(QUERY + "?x=11&y=11&z=11").json()["floor"], "Floor 3")

    def test_explicit_missing_static_directory_fails(self):
        with TemporaryDirectory() as directory, self.assertRaises(RuntimeError):
            make_app(static_dir=Path(directory) / "missing")
