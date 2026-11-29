"""Unit and API tests for Phase 0 PM Hub."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from apps.pm_hub.db import PMHubRepository
from apps.pm_hub.metrics import compute_metrics
from apps.pm_hub.seed_data import INITIAL_TASKS, PHASES
from apps.pm_hub.server import dispatch_request


class TestPMHubMetrics(unittest.TestCase):
    def test_compute_metrics_matches_exact_counts(self) -> None:
        metrics = compute_metrics(INITIAL_TASKS, PHASES)
        self.assertEqual(metrics["computed_by"], "python")
        self.assertEqual(metrics["total_tasks"], len(INITIAL_TASKS))
        expected_done = sum(1 for t in INITIAL_TASKS if t["status"] == "done")
        expected_pct = round((expected_done / len(INITIAL_TASKS)) * 100.0, 2)
        self.assertEqual(metrics["done_count"], expected_done)
        self.assertEqual(metrics["completion_pct"], expected_pct)
        self.assertEqual(
            metrics["pending_approval_count"],
            sum(1 for t in INITIAL_TASKS if t["status"] == "pending_approval"),
        )
        self.assertEqual(
            metrics["high_or_critical_risks"],
            sum(1 for t in INITIAL_TASKS if t["risk_level"] in {"high", "critical"}),
        )


class TestPMHubAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_pm_hub.db"
        self.snap_path = Path(self.tmpdir.name) / "tracker_state.json"
        self.repo = PMHubRepository(db_path=self.db_path, snapshot_path=self.snap_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _call_json(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
        status, ctype, payload = dispatch_request(self.repo, method, path, raw)
        self.assertIn("application/json", ctype)
        return status, json.loads(payload.decode("utf-8"))

    def test_health_static_and_state(self) -> None:
        status, health = self._call_json("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")

        status, state = self._call_json("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(len(state["tasks"]), len(INITIAL_TASKS))
        self.assertIn("project_phases", state["flowcharts"])
        self.assertIn("system_architecture", state["flowcharts"])
        self.assertTrue(self.snap_path.exists())

        for asset in ["/", "/styles.css", "/app.js", "/api/report.md"]:
            code, _, data = dispatch_request(self.repo, "GET", asset)
            self.assertEqual(code, 200)
            self.assertGreater(len(data), 50)

    def test_crud_and_controller_decision_and_audit(self) -> None:
        status, created = self._call_json(
            "POST",
            "/api/tasks",
            {
                "title": "تست ایجاد تسک جدید",
                "phase_id": "P1",
                "module": "Testing",
                "priority": "P0",
                "status": "pending_approval",
                "risk_level": "high",
                "dependencies": ["T-003"],
            },
        )
        self.assertEqual(status, 201)
        task_id = created["task"]["id"]
        self.assertTrue(task_id.startswith("T-1"))

        status, approved = self._call_json(
            "POST",
            f"/api/tasks/{task_id}/decision",
            {"decision": "approve", "note": "تایید شد جهت تست"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(approved["task"]["approval_status"], "approved")
        self.assertEqual(approved["task"]["status"], "in_progress")

        status, updated = self._call_json(
            "PATCH",
            f"/api/tasks/{task_id}",
            {"status": "done", "priority": "P1"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["task"]["status"], "done")
        self.assertEqual(updated["task"]["priority"], "P1")

        status, deleted = self._call_json("DELETE", f"/api/tasks/{task_id}")
        self.assertEqual(status, 200)
        self.assertEqual(deleted["deleted"], task_id)

        _, final_state = self._call_json("GET", "/api/state")
        actions = [entry["action"] for entry in final_state["audit_log"]]
        self.assertIn("task_created", actions)
        self.assertIn("controller_approve", actions)
        self.assertIn("task_updated", actions)
        self.assertIn("task_deleted", actions)

    def test_validation_and_not_found(self) -> None:
        status, err = self._call_json("POST", "/api/tasks", {"title": "", "phase_id": "P1"})
        self.assertEqual(status, 400)
        self.assertIn("error", err)

        status, err2 = self._call_json("PATCH", "/api/tasks/T-999", {"status": "done"})
        self.assertEqual(status, 404)
        self.assertIn("error", err2)

    def test_reload_from_snapshot(self) -> None:
        self.repo.create_task({"title": "تسک پایدار در اسنپ‌شات", "phase_id": "P2"})
        second_db = Path(self.tmpdir.name) / "rehydrated.db"
        repo2 = PMHubRepository(db_path=second_db, snapshot_path=self.snap_path)
        titles = [t["title"] for t in repo2.list_tasks()]
        self.assertIn("تسک پایدار در اسنپ‌شات", titles)


if __name__ == "__main__":
    unittest.main()
