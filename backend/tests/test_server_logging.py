import json
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


class ServerLoggingTests(unittest.TestCase):
    def test_real_uvicorn_logs_tracebacks_and_returns_generic_errors(self):
        backend = Path(__file__).resolve().parents[1]
        config = backend / "logging.json"
        if not config.exists():
            config = backend.parent / "logging.json"  # Runtime image location.
        script = '''
import sys
import uvicorn
from building_location.api.app import create_app
from building_location.api.settings import Settings
from building_location.application.location import LocationService

def fail(self, point):
    try:
        raise ValueError("invalid lookup state")
    except ValueError as cause:
        raise RuntimeError("lookup failed for point x=11") from cause

LocationService.locate = fail
app = create_app(Settings(dataset_path=sys.argv[1]))
uvicorn.run(app, fd=int(sys.argv[3]), log_config=sys.argv[2], access_log=False,
            proxy_headers=False, timeout_graceful_shutdown=2)
'''
        with socket.socket() as listener, TemporaryFile(mode="w+b") as output:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            process = subprocess.Popen(
                [sys.executable, "-c", script,
                 str(backend / "tests/fixtures/example_data.json"), str(config), str(listener.fileno())],
                stdout=output, stderr=subprocess.STDOUT, pass_fds=(listener.fileno(),),
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
            try:
                deadline = time.monotonic() + 10
                while True:
                    self.assertIsNone(process.poll(), "Uvicorn exited before readiness")
                    try:
                        with urlopen(url + "/health/ready", timeout=0.2) as response:
                            self.assertEqual(response.status, 200)
                        break
                    except (URLError, TimeoutError):
                        if time.monotonic() >= deadline:
                            self.fail("Uvicorn did not become ready")
                        time.sleep(0.05)
                for _ in range(2):
                    with self.assertRaises(HTTPError) as failed:
                        urlopen(url + "/api/v1/locations/query?x=11&y=11&z=11", timeout=2)
                    with failed.exception as response:
                        self.assertEqual(response.code, 500)
                        self.assertEqual(json.load(response), {"detail": "An internal error occurred."})
                        self.assertEqual(response.headers["Cache-Control"], "no-store")
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            output.seek(0)
            logs = output.read().decode()
        starts = re.findall(r"request_start correlation_id=([0-9a-f]{32})", logs)
        completions = re.findall(r"request_complete correlation_id=([0-9a-f]{32}) status=500", logs)
        self.assertEqual(len(set(starts)), 2, logs)
        self.assertEqual(completions, starts, logs)
        self.assertEqual(logs.count("ERROR uvicorn.error Exception in ASGI application"), 2, logs)
        self.assertIn("Traceback (most recent call last):", logs)
        self.assertIn("ValueError: invalid lookup state", logs)
        self.assertIn("RuntimeError: lookup failed for point x=11", logs)
        self.assertIn("in fail", logs)
        self.assertIn("in query_location", logs)
