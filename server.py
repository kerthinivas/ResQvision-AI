"""ResQVision AI — Local Hackathon Web Server & REST API.

Zero-dependency Python 3.14 server using the standard library.
Serves the responsive frontend from ./static and exposes REST endpoints for
assessment history, simulated agentic disaster analysis, and CSV/GeoJSON exports.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from resq_engine import (
    build_seed_assessments,
    export_detections_csv,
    export_detections_geojson,
    run_assessment_pipeline,
    validate_analysis_request,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DEFAULT_DATA_FILE = BASE_DIR / "data" / "assessments.json"


class AssessmentStore:
    """Thread-safe JSON persistence store for disaster assessments."""

    def __init__(self, data_file: Path = DEFAULT_DATA_FILE) -> None:
        self.data_file = data_file
        self._lock = threading.Lock()
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.data_file.exists():
            self.reset_demo()

    def _read_unsafe(self) -> list[dict[str, Any]]:
        try:
            raw = self.data_file.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _write_unsafe(self, records: list[dict[str, Any]]) -> None:
        tmp_file = self.data_file.with_suffix(".json.tmp")
        tmp_file.write_text(
            json.dumps(records, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp_file, self.data_file)

    def list_all(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read_unsafe()

    def get(self, assessment_id: str) -> dict[str, Any] | None:
        with self._lock:
            for item in self._read_unsafe():
                if item.get("id") == assessment_id:
                    return item
            return None

    def add(self, record: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            records = self._read_unsafe()
            records.insert(0, record)
            # Keep history bounded so embedded preview data stays snappy
            records = records[:25]
            self._write_unsafe(records)
            return record

    def delete(self, assessment_id: str) -> bool:
        with self._lock:
            records = self._read_unsafe()
            filtered = [r for r in records if r.get("id") != assessment_id]
            if len(filtered) == len(records):
                return False
            self._write_unsafe(filtered)
            return True

    def reset_demo(self) -> list[dict[str, Any]]:
        with self._lock:
            seeds = build_seed_assessments()
            self._write_unsafe(seeds)
            return seeds


def make_handler(store: AssessmentStore, static_dir: Path = STATIC_DIR):
    """Create a request handler bound to a specific AssessmentStore and static directory."""

    class ResQHandler(BaseHTTPRequestHandler):
        server_version = "ResQVisionAI/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            if os.environ.get("RESQ_QUIET") != "1":
                super().log_message(format, *args)

        def _send_security_headers(self, cache_control: str) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
            )
            self.send_header("Cache-Control", cache_control)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._send_security_headers("no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(
            self,
            status: int,
            data: bytes,
            content_type: str,
            download_filename: str | None = None,
            cache_control: str = "no-store",
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self._send_security_headers(cache_control)
            if download_filename:
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", download_filename)
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{safe_name}"',
                )
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None, "Invalid Content-Length header."

            if length < 0:
                return None, "Invalid Content-Length header."
            if length == 0:
                return {}, None
            if length > 12_000_000:
                return None, "Payload too large (max 12 MB)."

            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    return None, "JSON body must be an object."
                return parsed, None
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                return None, f"Malformed JSON payload: {exc}"

        def do_GET(self) -> None:  # noqa: N802
            try:
                parsed = urlparse(self.path)
                path = parsed.path
                query = parse_qs(parsed.query)

                if path == "/api/health":
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "status": "ok",
                            "service": "ResQVision AI",
                            "mode": "SIMULATED_DEMO",
                        },
                    )
                    return

                if path == "/api/assessments":
                    records = store.list_all()
                    self._send_json(HTTPStatus.OK, {"assessments": records})
                    return

                if path.startswith("/api/assessments/"):
                    assessment_id = path.split("/api/assessments/", 1)[1].strip("/")
                    record = store.get(assessment_id) if assessment_id else None
                    if not record:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Assessment not found."})
                        return
                    self._send_json(HTTPStatus.OK, {"assessment": record})
                    return

                if path in ("/api/export/csv", "/api/export/geojson"):
                    assessment_id = (query.get("id") or [""])[0].strip()
                    record = (
                        store.get(assessment_id)
                        if assessment_id
                        else (store.list_all()[0] if store.list_all() else None)
                    )
                    if not record:
                        self._send_json(
                            HTTPStatus.NOT_FOUND,
                            {"error": "Assessment not found for export."},
                        )
                        return

                    safe_id = re.sub(r"[^A-Za-z0-9_-]", "", str(record.get("id", "demo"))) or "demo"
                    if path == "/api/export/csv":
                        csv_text = export_detections_csv(record)
                        self._send_bytes(
                            HTTPStatus.OK,
                            csv_text.encode("utf-8"),
                            "text/csv; charset=utf-8",
                            download_filename=f"resqvision_{safe_id}_detections_demo.csv",
                        )
                        return

                    geojson_obj = export_detections_geojson(record)
                    geojson_bytes = json.dumps(geojson_obj, indent=2).encode("utf-8")
                    self._send_bytes(
                        HTTPStatus.OK,
                        geojson_bytes,
                        "application/geo+json; charset=utf-8",
                        download_filename=f"resqvision_{safe_id}_detections_demo.geojson",
                    )
                    return

                self._serve_static(path)
            except Exception:  # noqa: BLE001
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."})

        def do_POST(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path

                if path == "/api/analyze":
                    body, err = self._read_json_body()
                    if err:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": err})
                        return

                    is_valid, errors = validate_analysis_request(body or {})
                    if not is_valid:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": errors[0], "errors": errors},
                        )
                        return

                    record = run_assessment_pipeline(body or {})
                    store.add(record)
                    self._send_json(HTTPStatus.CREATED, {"assessment": record})
                    return

                if path == "/api/reset-demo":
                    records = store.reset_demo()
                    self._send_json(HTTPStatus.OK, {"assessments": records})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except Exception:  # noqa: BLE001
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."})

        def do_DELETE(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path
                if path.startswith("/api/assessments/"):
                    assessment_id = path.split("/api/assessments/", 1)[1].strip("/")
                    if not assessment_id:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing assessment ID."})
                        return
                    deleted = store.delete(assessment_id)
                    if not deleted:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Assessment not found."})
                        return
                    self._send_json(HTTPStatus.OK, {"deleted": assessment_id})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except Exception:  # noqa: BLE001
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."})

        def _serve_static(self, raw_path: str) -> None:
            rel_path = "index.html" if raw_path in ("/", "") else raw_path.lstrip("/")
            if not rel_path or "\x00" in rel_path:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid path."})
                return
            try:
                target = (static_dir / rel_path).resolve()
                static_root = static_dir.resolve()
                if not target.is_relative_to(static_root):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden path."})
                    return
            except OSError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid path."})
                return

            if not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"File not found: {rel_path}"})
                return

            mime, _ = mimetypes.guess_type(str(target))
            if target.suffix == ".svg":
                mime = "image/svg+xml"
            elif target.suffix == ".js":
                mime = "application/javascript; charset=utf-8"
            elif target.suffix == ".css":
                mime = "text/css; charset=utf-8"
            elif target.suffix == ".html":
                mime = "text/html; charset=utf-8"
            elif not mime:
                mime = "application/octet-stream"

            cache_hdr = "no-cache" if target.suffix == ".html" else "public, max-age=300"
            self._send_bytes(HTTPStatus.OK, target.read_bytes(), mime, cache_control=cache_hdr)

    return ResQHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    data_file: Path = DEFAULT_DATA_FILE,
) -> ThreadingHTTPServer:
    """Instantiate the configured HTTP server."""
    store = AssessmentStore(data_file=data_file)
    handler_cls = make_handler(store=store, static_dir=STATIC_DIR)
    return ThreadingHTTPServer((host, port), handler_cls)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ResQVision AI local server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8080")),
        help="Port to listen on (default: 8080)",
    )
    args = parser.parse_args()

    httpd = create_server(host=args.host, port=args.port)
    actual_port = httpd.server_address[1]
    print(f"ResQVision AI running at http://{args.host}:{actual_port} (SIMULATED DEMO MODE)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down ResQVision AI...")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
