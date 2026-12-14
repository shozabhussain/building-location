from concurrent.futures import ThreadPoolExecutor
import re
from threading import Barrier
import unittest
from unittest.mock import patch

from building_location.logging import correlation_id
from test_api import client, make_app, QUERY


class FlowLoggingTests(unittest.TestCase):
    def test_info_success_validation_and_default_debug_filtering(self):
        with self.assertLogs("building_location", level="INFO") as logs:
            with client(make_app()) as session:
                self.assertEqual(session.get(QUERY + "?x=11&y=11&z=11").status_code, 200)
                self.assertEqual(session.get(QUERY + "?x=invalid&y=11&z=11").status_code, 422)
        output = "\n".join(logs.output)
        self.assertRegex(output, r"dataset_loaded buildings=1 floors=6 elapsed_ms=\d+\.\d+")
        starts = re.findall(r"request_start correlation_id=([0-9a-f]{32})", output)
        self.assertEqual(len(set(starts)), 2)
        self.assertRegex(output, rf"request_complete correlation_id={starts[0]} status=200 elapsed_ms=\d+\.\d+ outcome=FLOOR_FOUND")
        self.assertRegex(output, rf"request_complete correlation_id={starts[1]} status=422 elapsed_ms=\d+\.\d+ outcome=-")
        self.assertNotIn("point_accepted", output)
        self.assertEqual(correlation_id.get(), "-")

    def test_debug_stages_and_unsuccessful_results(self):
        for dataset, point, outcome, stages in [
            ("example_data.json", "11&y=11&z=11", "FLOOR_FOUND", ["building_candidate_filtering", "exact_building_matching", "floor_checks", "floor_matching"]),
            ("example_data.json", "987654321&y=11&z=11", "NO_BUILDING", ["exact_building_matching"]),
            ("empty.json", "11&y=11&z=11", "NO_BUILDING", ["empty_dataset"]),
        ]:
            with self.subTest(dataset=dataset, outcome=outcome):
                with client(make_app(dataset)) as session, self.assertLogs("building_location", level="DEBUG") as logs:
                    response = session.get(QUERY + "?x=" + point)
                self.assertEqual(response.json()["outcome"], outcome)
                output = "\n".join(logs.output)
                for event in ["point_accepted", "final_result", *stages]:
                    self.assertIn(event, output)
                ids = re.findall(r"correlation_id=([0-9a-f]{32})", output)
                self.assertEqual(len(set(ids)), 1, output)
                self.assertEqual(len(ids), len(logs.records), output)

    def test_concurrent_failure_is_isolated_and_followup_gets_new_id(self):
        app = make_app()
        barrier = Barrier(2)
        observed = []
        with client(app) as session:
            original = app.state.location_service.locate

            def locate(point):
                observed.append(correlation_id.get())
                barrier.wait(timeout=5)
                if point.x < 0:
                    raise RuntimeError("lookup failed")
                return original(point)

            with self.assertLogs("building_location", level="DEBUG") as logs:
                with patch.object(app.state.location_service, "locate", side_effect=locate), ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(session.get, QUERY + f"?x={x}&y=11&z=11") for x in (-1, 11)]
                    self.assertEqual([f.result().status_code for f in futures], [500, 200])
                self.assertEqual(session.get(QUERY + "?x=11&y=11&z=11").status_code, 200)
        output = "\n".join(logs.output)
        starts = re.findall(r"request_start correlation_id=([0-9a-f]{32})", output)
        self.assertEqual(len(set(starts)), 3, output)
        self.assertEqual(set(observed), set(starts[:2]))
        failed_id = re.search(r"request_complete correlation_id=([0-9a-f]{32}) status=500", output)[1]
        debug_ids = re.findall(r"point_accepted correlation_id=([0-9a-f]{32})", output)
        self.assertEqual(set(debug_ids), set(starts) - {failed_id})
        self.assertEqual(correlation_id.get(), "-")
