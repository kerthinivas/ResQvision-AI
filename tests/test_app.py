"""Automated unit, security, workflow, accessibility, and HTTP integration tests for ResQVision AI."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from resq_engine import (
    DATA_SOURCE_LABEL,
    DISASTER_TYPES,
    export_detections_csv,
    export_detections_geojson,
    run_assessment_pipeline,
    validate_analysis_request,
)
from server import STATIC_DIR, AssessmentStore, create_server


class ResQEngineTests(unittest.TestCase):
    def test_validation_rejects_invalid_inputs_and_unsafe_payloads(self) -> None:
        ok, errs = validate_analysis_request({})
        self.assertFalse(ok)
        self.assertGreaterEqual(len(errs), 3)

        ok2, errs2 = validate_analysis_request(
            {"disaster_type": "Tsunami", "location": "A", "image_name": ""}
        )
        self.assertFalse(ok2)
        self.assertEqual(len(errs2), 3)

        # Unsafe image_preview scheme rejected
        ok3, errs3 = validate_analysis_request(
            {
                "disaster_type": "Flood",
                "location": "Sector 5",
                "image_name": "scene.png",
                "image_preview": "javascript:alert(1)",
            }
        )
        self.assertFalse(ok3)
        self.assertTrue(any("preview" in e.lower() for e in errs3))

        # Non-numeric telemetry rejected cleanly
        ok4, errs4 = validate_analysis_request(
            {
                "disaster_type": "Flood",
                "location": "Sector 5",
                "image_name": "scene.png",
                "telemetry": {"width": "not-a-number"},
            }
        )
        self.assertFalse(ok4)
        self.assertTrue(any("numeric" in e.lower() for e in errs4))

    def test_pipeline_runs_for_all_disaster_types_and_links_agents(self) -> None:
        required_report_keys = {
            "situation_summary",
            "key_observations",
            "priority_categories",
            "reasons_for_prioritisation",
            "recommended_next_steps",
            "limitations",
            "data_confidence",
            "disclaimer",
        }
        for dtype in DISASTER_TYPES:
            record = run_assessment_pipeline(
                {
                    "disaster_type": dtype,
                    "location": f"Test Sector {dtype}",
                    "image_name": f"../../{dtype.lower()}_frame.png",
                    "telemetry": {
                        "width": 1024,
                        "height": 768,
                        "file_size_kb": 240.0,
                        "brightness": 0.45,
                        "contrast": 0.38,
                        "water_ratio": 0.3,
                        "vegetation_ratio": 0.2,
                        "rubble_tone_ratio": 0.3,
                    },
                }
            )
            self.assertEqual(record["image_name"], f"{dtype.lower()}_frame.png")
            self.assertEqual(record["data_source"], DATA_SOURCE_LABEL)
            self.assertTrue(record["is_simulated"])
            self.assertEqual(len(record["agents"]), 5)
            self.assertEqual(
                [a["name"] for a in record["agents"]],
                [
                    "Vision Analyst",
                    "Damage Analyst",
                    "Geo Analyst",
                    "Priority Analyst",
                    "Response Coordinator",
                ],
            )
            self.assertTrue(required_report_keys.issubset(record["response_report"].keys()))
            self.assertIn("SIMULATED DEMO", record["response_report"]["disclaimer"])
            self.assertIn(f"Test Sector {dtype}", record["response_report"]["situation_summary"])
            self.assertGreaterEqual(len(record["detections"]), 5)
            for det in record["detections"]:
                self.assertEqual(det["data_source"], DATA_SOURCE_LABEL)
                self.assertEqual(det["coordinate_status"], "DEMO_ILLUSTRATIVE_ONLY")

    def test_csv_neutralizes_formula_injection_and_geojson_has_disclaimers(self) -> None:
        record = run_assessment_pipeline(
            {
                "disaster_type": "Flood",
                "location": "=CMD('calc')",
                "image_name": "harbor.png",
            }
        )
        csv_text = export_detections_csv(record)
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(len(rows), len(record["detections"]))
        for row in rows:
            self.assertEqual(row["data_source"], DATA_SOURCE_LABEL)
            self.assertTrue(row["location"].startswith("'="))
            self.assertTrue(row["object_class"])
            self.assertTrue(row["bounding_box"])
            self.assertTrue(row["latitude"])
            self.assertTrue(row["longitude"])
            self.assertTrue(row["timestamp"])
            self.assertTrue(row["confidence"])

        geojson = export_detections_geojson(record)
        self.assertEqual(geojson["type"], "FeatureCollection")
        self.assertEqual(geojson["metadata"]["data_source"], DATA_SOURCE_LABEL)
        self.assertIn("SIMULATED DEMO", geojson["metadata"]["disclaimer"])
        kinds = {f["properties"]["feature_kind"] for f in geojson["features"]}
        self.assertEqual(kinds, {"detection_marker", "affected_zone_demo", "nearby_facility_demo"})
        self.assertGreater(len(geojson["features"]), len(record["detections"]))


class StorePersistenceTests(unittest.TestCase):
    def test_corrupted_json_recovers_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_file = Path(tmpdir) / "assessments.json"
            data_file.write_text("{broken json", encoding="utf-8")
            store = AssessmentStore(data_file=data_file)
            self.assertEqual(store.list_all(), [])
            reset = store.reset_demo()
            self.assertEqual(len(reset), 2)


class AccessibilityAndFrontendSmokeTests(unittest.TestCase):
    def test_accessibility_markup_and_focus_styles_present(self) -> None:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn('class="skip-link"', html)
        self.assertIn('aria-current="page"', html)
        self.assertIn('aria-live="polite"', html)
        # Ensure hidden file input is not nested inside dropzone role="button"
        self.assertLess(html.index('id="image-input"'), html.index('id="dropzone"'))
        self.assertIn(":focus-visible", css)
        self.assertIn(".skip-link", css)
        self.assertIn("updateMapViewBox", js)
        self.assertIn("selectMapElement", js)
        self.assertIn("aria-invalid", js)


class ServerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.data_file = Path(cls._tmpdir.name) / "assessments.json"
        cls.httpd = create_server(host="127.0.0.1", port=0, data_file=cls.data_file)
        cls.port = cls.httpd.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls._tmpdir.cleanup()

    def _request(self, path: str, method: str = "GET", payload: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8")

    def test_static_assets_security_headers_and_path_traversal(self) -> None:
        status, headers, body = self._request("/")
        self.assertEqual(status, 200)
        self.assertIn("ResQVision", body)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertIn("Content-Security-Policy", headers)

        for asset in ("/styles.css", "/app.js", "/samples/flood_coastal_demo.svg"):
            st, _, _ = self._request(asset)
            self.assertEqual(st, 200)

        # Path traversal attempt must never serve backend python files
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request("/../server.py")
        self.assertIn(ctx.exception.code, (403, 404))
        ctx.exception.close()

        st, _, health_raw = self._request("/api/health")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(health_raw)["mode"], "SIMULATED_DEMO")

    def test_full_analyze_export_delete_and_reset_flow(self) -> None:
        st, _, list_raw = self._request("/api/assessments")
        self.assertEqual(st, 200)
        initial = json.loads(list_raw)["assessments"]
        self.assertGreaterEqual(len(initial), 2)

        # Validation error returns HTTP 400
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request("/api/analyze", method="POST", payload={"disaster_type": "Flood"})
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        # Non-numeric telemetry returns HTTP 400 (never 500)
        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            self._request(
                "/api/analyze",
                method="POST",
                payload={
                    "disaster_type": "Flood",
                    "location": "Sector 9",
                    "image_name": "test.png",
                    "telemetry": {"width": "bad"},
                },
            )
        self.assertEqual(ctx2.exception.code, 400)
        ctx2.exception.close()

        # Valid analyze request creates and persists record
        st, _, created_raw = self._request(
            "/api/analyze",
            method="POST",
            payload={
                "disaster_type": "Cyclone",
                "location": "East Jetty Demo Zone",
                "image_name": "cyclone_test.png",
                "telemetry": {"width": 800, "height": 500, "file_size_kb": 95.0},
            },
        )
        self.assertEqual(st, 201)
        created = json.loads(created_raw)["assessment"]
        new_id = created["id"]

        # GET single assessment by ID works and unknown ID returns 404
        st, _, single_raw = self._request(f"/api/assessments/{new_id}")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(single_raw)["assessment"]["id"], new_id)

        with self.assertRaises(urllib.error.HTTPError) as ctx_missing:
            self._request("/api/assessments/does-not-exist")
        self.assertEqual(ctx_missing.exception.code, 404)
        ctx_missing.exception.close()

        # CSV & GeoJSON exports work for created record
        st, headers, csv_body = self._request(f"/api/export/csv?id={new_id}")
        self.assertEqual(st, 200)
        self.assertIn("text/csv", headers.get("Content-Type", ""))
        self.assertIn("SIMULATED_DEMO", csv_body)

        st, headers, geo_body = self._request(f"/api/export/geojson?id={new_id}")
        self.assertEqual(st, 200)
        self.assertIn("geo+json", headers.get("Content-Type", ""))
        geo_obj = json.loads(geo_body)
        self.assertEqual(geo_obj["type"], "FeatureCollection")

        # Unknown export returns 404
        with self.assertRaises(urllib.error.HTTPError) as ctx3:
            self._request("/api/export/csv?id=does-not-exist")
        self.assertEqual(ctx3.exception.code, 404)
        ctx3.exception.close()

        # Delete created record
        st, _, del_raw = self._request(f"/api/assessments/{new_id}", method="DELETE")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(del_raw)["deleted"], new_id)

        # Reset demo restores 2 seeded scenarios
        st, _, reset_raw = self._request("/api/reset-demo", method="POST")
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(reset_raw)["assessments"]), 2)


if __name__ == "__main__":
    unittest.main()
