"""SQLite persistence, audit logging, and Git-friendly JSON snapshot sync for PM Hub."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from .metrics import compute_metrics, render_markdown_report
from .seed_data import (
    FLOWCHART_GRAPHS,
    GOVERNANCE_RULES,
    INITIAL_TASKS,
    PHASES,
    PRIORITIES,
    RISK_LEVELS,
    WORKFLOW_STAGES,
)

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

VALID_STATUSES = {s["id"] for s in WORKFLOW_STAGES}
VALID_PRIORITIES = {p["id"] for p in PRIORITIES}
VALID_RISKS = {r["id"] for r in RISK_LEVELS}
VALID_PHASES = {p["id"] for p in PHASES}
VALID_APPROVALS = {"not_requested", "pending", "approved", "changes_requested"}


def now_iso() -> str:
    """Return current ISO-8601 timestamp in Asia/Tehran (+03:30)."""
    return datetime.now(TEHRAN_TZ).replace(microsecond=0).isoformat()


class PMHubRepository:
    """Single source of truth for tasks, approvals, and audit logs."""

    def __init__(self, db_path: Path, snapshot_path: Path | None = None) -> None:
        self.db_path = Path(db_path)
        self.snapshot_path = Path(snapshot_path) if snapshot_path is not None else None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if self.snapshot_path is not None:
            self.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._seed_if_empty()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    phase_id TEXT NOT NULL,
                    module TEXT NOT NULL DEFAULT 'General',
                    priority TEXT NOT NULL DEFAULT 'P1',
                    status TEXT NOT NULL DEFAULT 'backlog',
                    risk_level TEXT NOT NULL DEFAULT 'medium',
                    dependencies_json TEXT NOT NULL DEFAULT '[]',
                    acceptance_criteria TEXT NOT NULL DEFAULT '',
                    controller_notes TEXT NOT NULL DEFAULT '',
                    approval_status TEXT NOT NULL DEFAULT 'not_requested',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    task_id TEXT,
                    summary TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}'
                );
                """
            )

    def _seed_if_empty(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            if count > 0:
                return

            ts = now_iso()
            seed_tasks = INITIAL_TASKS
            seed_source = "seed_data.py"

            if self.snapshot_path is not None and self.snapshot_path.exists():
                try:
                    loaded = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
                    if isinstance(loaded.get("tasks"), list) and loaded["tasks"]:
                        seed_tasks = loaded["tasks"]
                        seed_source = self.snapshot_path.name
                except (json.JSONDecodeError, OSError):
                    seed_tasks = INITIAL_TASKS

            for item in seed_tasks:
                conn.execute(
                    """
                    INSERT INTO tasks (
                        id, title, description, phase_id, module, priority, status,
                        risk_level, dependencies_json, acceptance_criteria,
                        controller_notes, approval_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["id"],
                        item["title"],
                        item.get("description", ""),
                        item["phase_id"],
                        item.get("module", "General"),
                        item.get("priority", "P1"),
                        item.get("status", "backlog"),
                        item.get("risk_level", "medium"),
                        json.dumps(item.get("dependencies", []), ensure_ascii=False),
                        item.get("acceptance_criteria", ""),
                        item.get("controller_notes", ""),
                        item.get("approval_status", "not_requested"),
                        item.get("created_at", ts),
                        item.get("updated_at", ts),
                    ),
                )

            conn.execute(
                """
                INSERT INTO audit_log (timestamp, actor, action, task_id, summary, details_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    "PM Agent",
                    "system_init",
                    None,
                    f"راه‌اندازی اولیه PM Hub با {len(seed_tasks)} تسک از منبع {seed_source}",
                    json.dumps({"task_count": len(seed_tasks), "source": seed_source}, ensure_ascii=False),
                ),
            )
        self._export_snapshot()

    def _row_to_task(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"],
            "phase_id": row["phase_id"],
            "module": row["module"],
            "priority": row["priority"],
            "status": row["status"],
            "risk_level": row["risk_level"],
            "dependencies": json.loads(row["dependencies_json"]),
            "acceptance_criteria": row["acceptance_criteria"],
            "controller_notes": row["controller_notes"],
            "approval_status": row["approval_status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tasks ORDER BY phase_id ASC, id ASC").fetchall()
        return [self._row_to_task(r) for r in rows]

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_task(row) if row is not None else None

    def list_audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "timestamp": r["timestamp"],
                "actor": r["actor"],
                "action": r["action"],
                "task_id": r["task_id"],
                "summary": r["summary"],
                "details": json.loads(r["details_json"]),
            }
            for r in rows
        ]

    def _generate_task_id(self, conn: sqlite3.Connection, phase_id: str) -> str:
        phase_num = phase_id.replace("P", "")
        prefix = f"T-{phase_num}"
        rows = conn.execute("SELECT id FROM tasks WHERE id LIKE ?", (f"{prefix}%",)).fetchall()
        max_seq = 0
        for row in rows:
            raw = row["id"]
            if raw.startswith(prefix) and raw[len(prefix) :].isdigit():
                seq = int(raw[len(prefix) :])
                if seq > max_seq:
                    max_seq = seq
        return f"{prefix}{max_seq + 1:02d}"

    def _validate_task_fields(self, data: dict[str, Any], is_create: bool = False) -> None:
        if is_create and not str(data.get("title", "")).strip():
            raise ValueError("عنوان تسک الزامی است.")
        if "phase_id" in data and data["phase_id"] not in VALID_PHASES:
            raise ValueError(f"فاز نامعتبر است: {data['phase_id']}")
        if "priority" in data and data["priority"] not in VALID_PRIORITIES:
            raise ValueError(f"اولویت نامعتبر است: {data['priority']}")
        if "status" in data and data["status"] not in VALID_STATUSES:
            raise ValueError(f"وضعیت نامعتبر است: {data['status']}")
        if "risk_level" in data and data["risk_level"] not in VALID_RISKS:
            raise ValueError(f"سطح ریسک نامعتبر است: {data['risk_level']}")
        if "approval_status" in data and data["approval_status"] not in VALID_APPROVALS:
            raise ValueError(f"وضعیت تایید نامعتبر است: {data['approval_status']}")

    def create_task(self, payload: dict[str, Any], actor: str = "Controller") -> dict[str, Any]:
        self._validate_task_fields(payload, is_create=True)
        phase_id = payload.get("phase_id", "P0")
        if phase_id not in VALID_PHASES:
            raise ValueError(f"فاز نامعتبر است: {phase_id}")

        ts = now_iso()
        deps = payload.get("dependencies", [])
        if isinstance(deps, str):
            deps = [d.strip() for d in deps.split(",") if d.strip()]

        status = payload.get("status", "backlog")
        approval_status = payload.get(
            "approval_status",
            "pending" if status == "pending_approval" else "not_requested",
        )

        with self._connect() as conn:
            task_id = str(payload.get("id", "")).strip() or self._generate_task_id(conn, phase_id)
            exists = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if exists:
                raise ValueError(f"شناسه تسک تکراری است: {task_id}")

            conn.execute(
                """
                INSERT INTO tasks (
                    id, title, description, phase_id, module, priority, status,
                    risk_level, dependencies_json, acceptance_criteria,
                    controller_notes, approval_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    str(payload["title"]).strip(),
                    str(payload.get("description", "")).strip(),
                    phase_id,
                    str(payload.get("module", "General")).strip() or "General",
                    payload.get("priority", "P1"),
                    status,
                    payload.get("risk_level", "medium"),
                    json.dumps(deps, ensure_ascii=False),
                    str(payload.get("acceptance_criteria", "")).strip(),
                    str(payload.get("controller_notes", "")).strip(),
                    approval_status,
                    ts,
                    ts,
                ),
            )
            conn.execute(
                """
                INSERT INTO audit_log (timestamp, actor, action, task_id, summary, details_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    actor,
                    "task_created",
                    task_id,
                    f"ایجاد تسک {task_id}: {str(payload['title']).strip()}",
                    json.dumps({"phase_id": phase_id, "priority": payload.get("priority", "P1")}, ensure_ascii=False),
                ),
            )

        self._export_snapshot()
        created = self.get_task(task_id)
        assert created is not None
        return created

    def update_task(self, task_id: str, payload: dict[str, Any], actor: str = "Controller") -> dict[str, Any]:
        existing = self.get_task(task_id)
        if existing is None:
            raise KeyError(f"تسک یافت نشد: {task_id}")

        self._validate_task_fields(payload, is_create=False)
        ts = now_iso()

        editable_fields = [
            "title",
            "description",
            "phase_id",
            "module",
            "priority",
            "status",
            "risk_level",
            "acceptance_criteria",
            "controller_notes",
            "approval_status",
        ]
        updated = dict(existing)
        changes: dict[str, dict[str, Any]] = {}

        for field in editable_fields:
            if field in payload:
                new_val = payload[field]
                if isinstance(new_val, str):
                    new_val = new_val.strip()
                if field == "title" and not new_val:
                    raise ValueError("عنوان تسک نمی‌تواند خالی باشد.")
                if new_val != existing[field]:
                    changes[field] = {"from": existing[field], "to": new_val}
                    updated[field] = new_val

        if "dependencies" in payload:
            deps = payload["dependencies"]
            if isinstance(deps, str):
                deps = [d.strip() for d in deps.split(",") if d.strip()]
            if deps != existing["dependencies"]:
                changes["dependencies"] = {"from": existing["dependencies"], "to": deps}
                updated["dependencies"] = deps

        if updated["status"] == "pending_approval" and "approval_status" not in payload:
            updated["approval_status"] = "pending"

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET title = ?, description = ?, phase_id = ?, module = ?, priority = ?,
                    status = ?, risk_level = ?, dependencies_json = ?,
                    acceptance_criteria = ?, controller_notes = ?, approval_status = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    updated["title"],
                    updated["description"],
                    updated["phase_id"],
                    updated["module"],
                    updated["priority"],
                    updated["status"],
                    updated["risk_level"],
                    json.dumps(updated["dependencies"], ensure_ascii=False),
                    updated["acceptance_criteria"],
                    updated["controller_notes"],
                    updated["approval_status"],
                    ts,
                    task_id,
                ),
            )
            if changes:
                conn.execute(
                    """
                    INSERT INTO audit_log (timestamp, actor, action, task_id, summary, details_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ts,
                        actor,
                        "task_updated",
                        task_id,
                        f"به‌روزرسانی تسک {task_id} ({', '.join(changes.keys())})",
                        json.dumps(changes, ensure_ascii=False),
                    ),
                )

        self._export_snapshot()
        refreshed = self.get_task(task_id)
        assert refreshed is not None
        return refreshed

    def apply_controller_decision(
        self,
        task_id: str,
        decision: str,
        note: str = "",
        next_status: str | None = None,
    ) -> dict[str, Any]:
        existing = self.get_task(task_id)
        if existing is None:
            raise KeyError(f"تسک یافت نشد: {task_id}")
        if decision not in {"approve", "request_changes"}:
            raise ValueError("تصمیم کنترل‌گر باید approve یا request_changes باشد.")

        ts = now_iso()
        if decision == "approve":
            target_status = next_status or ("done" if existing["phase_id"] == "P0" and existing["id"] == "T-003" else "in_progress")
            if target_status not in VALID_STATUSES:
                raise ValueError(f"وضعیت مقصد نامعتبر است: {target_status}")
            approval_status = "approved"
            summary = f"تایید کنترل‌گر برای تسک {task_id} (انتقال به {target_status})"
        else:
            target_status = next_status or "design"
            if target_status not in VALID_STATUSES:
                raise ValueError(f"وضعیت مقصد نامعتبر است: {target_status}")
            approval_status = "changes_requested"
            summary = f"درخواست اصلاح کنترل‌گر برای تسک {task_id} (بازگشت به {target_status})"

        merged_note = note.strip() or existing["controller_notes"]

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET status = ?, approval_status = ?, controller_notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (target_status, approval_status, merged_note, ts, task_id),
            )
            conn.execute(
                """
                INSERT INTO audit_log (timestamp, actor, action, task_id, summary, details_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    "Controller",
                    f"controller_{decision}",
                    task_id,
                    summary,
                    json.dumps(
                        {
                            "from_status": existing["status"],
                            "to_status": target_status,
                            "note": merged_note,
                        },
                        ensure_ascii=False,
                    ),
                ),
            )

        self._export_snapshot()
        refreshed = self.get_task(task_id)
        assert refreshed is not None
        return refreshed

    def delete_task(self, task_id: str, actor: str = "Controller") -> None:
        existing = self.get_task(task_id)
        if existing is None:
            raise KeyError(f"تسک یافت نشد: {task_id}")
        ts = now_iso()
        with self._connect() as conn:
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            conn.execute(
                """
                INSERT INTO audit_log (timestamp, actor, action, task_id, summary, details_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    actor,
                    "task_deleted",
                    task_id,
                    f"حذف تسک {task_id}: {existing['title']}",
                    json.dumps({"deleted_title": existing["title"]}, ensure_ascii=False),
                ),
            )
        self._export_snapshot()

    def get_full_state(self) -> dict[str, Any]:
        tasks = self.list_tasks()
        metrics = compute_metrics(tasks, PHASES)
        audit_log = self.list_audit_log(limit=120)
        return {
            "project": {
                "name": "investment-antigravity",
                "title": "مرکز کنترل تعاملی مدیریت پروژه (PM Hub)",
                "market": "بورس اوراق بهادار تهران و کدال",
                "sources": [
                    {"name": "رهآورد ۳۶۵", "url": "https://rahavard365.com/"},
                    {"name": "کارگزاری مفید", "url": "https://login.emofid.com/Login"},
                ],
                "server_time": now_iso(),
            },
            "phases": PHASES,
            "workflow_stages": WORKFLOW_STAGES,
            "priorities": PRIORITIES,
            "risk_levels": RISK_LEVELS,
            "governance_rules": GOVERNANCE_RULES,
            "flowcharts": FLOWCHART_GRAPHS,
            "tasks": tasks,
            "metrics": metrics,
            "audit_log": audit_log,
        }

    def get_markdown_report(self) -> str:
        tasks = self.list_tasks()
        metrics = compute_metrics(tasks, PHASES)
        return render_markdown_report(tasks, PHASES, metrics, now_iso())

    def _export_snapshot(self) -> None:
        if self.snapshot_path is None:
            return
        tasks = self.list_tasks()
        metrics = compute_metrics(tasks, PHASES)
        payload = {
            "schema_version": 1,
            "exported_at": now_iso(),
            "metrics": metrics,
            "tasks": tasks,
        }
        self.snapshot_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
