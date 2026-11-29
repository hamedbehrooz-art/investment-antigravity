"""Local HTTP server and REST API for the Interactive PM Control Center."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .db import PMHubRepository

ROOT_DIR = Path(__file__).resolve().parents[2]
STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_DB_PATH = ROOT_DIR / "data" / "pm_hub.db"
DEFAULT_SNAPSHOT_PATH = ROOT_DIR / "data" / "tracker_state.json"


def dispatch_request(
    repo: PMHubRepository,
    method: str,
    raw_path: str,
    raw_body: bytes = b"",
    static_dir: Path = STATIC_DIR,
) -> tuple[int, str, bytes]:
    """Handle an HTTP request and return (status_code, content_type, body_bytes)."""
    parsed = urlparse(raw_path)
    path = parsed.path

    def json_resp(status: int, data: Any) -> tuple[int, str, bytes]:
        return (
            int(status),
            "application/json; charset=utf-8",
            json.dumps(data, ensure_ascii=False).encode("utf-8"),
        )

    def parse_json_body() -> dict[str, Any]:
        text = raw_body.decode("utf-8") if raw_body else "{}"
        try:
            parsed_body = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"بدنه JSON نامعتبر است: {exc}") from exc
        if not isinstance(parsed_body, dict):
            raise ValueError("ورودی JSON باید یک آبجکت باشد.")
        return parsed_body

    if method == "GET":
        if path == "/api/health":
            return json_resp(HTTPStatus.OK, {"status": "ok", "service": "pm-hub"})
        if path == "/api/state":
            return json_resp(HTTPStatus.OK, repo.get_full_state())
        if path == "/api/tasks":
            return json_resp(HTTPStatus.OK, {"tasks": repo.list_tasks()})
        if path == "/api/report.md":
            return (
                int(HTTPStatus.OK),
                "text/markdown; charset=utf-8",
                repo.get_markdown_report().encode("utf-8"),
            )
        if path.startswith("/api/"):
            return json_resp(HTTPStatus.NOT_FOUND, {"error": "مسیر API یافت نشد."})

        rel = "index.html" if path in {"", "/"} else path.lstrip("/")
        candidate = (static_dir / rel).resolve()
        if not str(candidate).startswith(str(static_dir.resolve())) or not candidate.is_file():
            return json_resp(HTTPStatus.NOT_FOUND, {"error": "فایل یافت نشد."})
        mime, _ = mimetypes.guess_type(str(candidate))
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/json",
        }:
            content_type = f"{content_type}; charset=utf-8"
        return (int(HTTPStatus.OK), content_type, candidate.read_bytes())

    try:
        if method == "POST":
            body = parse_json_body()
            if path == "/api/tasks":
                actor = str(body.pop("actor", "Controller"))
                task = repo.create_task(body, actor=actor)
                return json_resp(HTTPStatus.CREATED, {"task": task, "state": repo.get_full_state()})

            parts = [p for p in path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "tasks" and parts[3] == "decision":
                task = repo.apply_controller_decision(
                    task_id=parts[2],
                    decision=str(body.get("decision", "")),
                    note=str(body.get("note", "")),
                    next_status=body.get("next_status"),
                )
                return json_resp(HTTPStatus.OK, {"task": task, "state": repo.get_full_state()})
            return json_resp(HTTPStatus.NOT_FOUND, {"error": "مسیر API یافت نشد."})

        if method == "PATCH":
            parts = [p for p in path.split("/") if p]
            if len(parts) != 3 or parts[0] != "api" or parts[1] != "tasks":
                return json_resp(HTTPStatus.NOT_FOUND, {"error": "مسیر API یافت نشد."})
            body = parse_json_body()
            actor = str(body.pop("actor", "Controller"))
            task = repo.update_task(parts[2], body, actor=actor)
            return json_resp(HTTPStatus.OK, {"task": task, "state": repo.get_full_state()})

        if method == "DELETE":
            parts = [p for p in path.split("/") if p]
            if len(parts) != 3 or parts[0] != "api" or parts[1] != "tasks":
                return json_resp(HTTPStatus.NOT_FOUND, {"error": "مسیر API یافت نشد."})
            repo.delete_task(parts[2], actor="Controller")
            return json_resp(HTTPStatus.OK, {"deleted": parts[2], "state": repo.get_full_state()})

        return json_resp(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "متد مجاز نیست."})
    except ValueError as exc:
        return json_resp(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
    except KeyError as exc:
        return json_resp(HTTPStatus.NOT_FOUND, {"error": str(exc)})


def create_server(
    host: str = "127.0.0.1",
    port: int = 8795,
    db_path: Path = DEFAULT_DB_PATH,
    snapshot_path: Path | None = DEFAULT_SNAPSHOT_PATH,
) -> ThreadingHTTPServer:
    """Create and return a configured ThreadingHTTPServer instance."""
    repo = PMHubRepository(db_path=db_path, snapshot_path=snapshot_path)

    class PMHubHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            if os.environ.get("PM_HUB_QUIET") == "1":
                return
            super().log_message(format, *args)

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length > 0 else b""
            status, content_type, body = dispatch_request(repo, method, self.path, raw_body)
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def do_PATCH(self) -> None:
            self._handle("PATCH")

        def do_DELETE(self) -> None:
            self._handle("DELETE")

    return ThreadingHTTPServer((host, port), PMHubHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the investment-antigravity PM Hub local server.")
    parser.add_argument("--host", default=os.environ.get("PM_HUB_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PM_HUB_PORT", "8795")))
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port)
    print(f"PM Hub running at http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down PM Hub...", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    sys.exit(main())
