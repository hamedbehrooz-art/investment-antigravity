"""Pure Python calculation engine for PM Hub KPIs and analytics (Rule 4)."""

from __future__ import annotations

from collections import Counter
from typing import Any


def compute_metrics(tasks: list[dict[str, Any]], phases: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute all tracker metrics deterministically in Python."""
    total_tasks = len(tasks)
    status_counts = Counter(t["status"] for t in tasks)
    priority_counts = Counter(t["priority"] for t in tasks)
    risk_counts = Counter(t["risk_level"] for t in tasks)

    done_count = status_counts.get("done", 0)
    pending_approval_count = status_counts.get("pending_approval", 0)
    in_progress_count = status_counts.get("in_progress", 0)
    blocked_count = status_counts.get("blocked", 0)
    high_or_critical_risks = risk_counts.get("high", 0) + risk_counts.get("critical", 0)

    completion_pct = round((done_count / total_tasks) * 100.0, 2) if total_tasks > 0 else 0.0

    phase_breakdown: dict[str, dict[str, Any]] = {}
    for phase in phases:
        pid = phase["id"]
        phase_tasks = [t for t in tasks if t["phase_id"] == pid]
        p_total = len(phase_tasks)
        p_done = sum(1 for t in phase_tasks if t["status"] == "done")
        p_pending = sum(1 for t in phase_tasks if t["status"] == "pending_approval")
        p_in_progress = sum(1 for t in phase_tasks if t["status"] == "in_progress")
        p_blocked = sum(1 for t in phase_tasks if t["status"] == "blocked")
        p_pct = round((p_done / p_total) * 100.0, 2) if p_total > 0 else 0.0

        if p_total == 0:
            p_status = "empty"
        elif p_done == p_total:
            p_status = "done"
        elif p_blocked > 0:
            p_status = "blocked"
        elif p_in_progress > 0:
            p_status = "in_progress"
        elif p_pending > 0:
            p_status = "pending_approval"
        else:
            p_status = "backlog"

        phase_breakdown[pid] = {
            "phase_id": pid,
            "total": p_total,
            "done": p_done,
            "pending_approval": p_pending,
            "in_progress": p_in_progress,
            "blocked": p_blocked,
            "completion_pct": p_pct,
            "computed_status": p_status,
        }

    return {
        "computed_by": "python",
        "total_tasks": total_tasks,
        "done_count": done_count,
        "completion_pct": completion_pct,
        "pending_approval_count": pending_approval_count,
        "in_progress_count": in_progress_count,
        "blocked_count": blocked_count,
        "p0_count": priority_counts.get("P0", 0),
        "high_or_critical_risks": high_or_critical_risks,
        "by_status": dict(status_counts),
        "by_priority": dict(priority_counts),
        "by_risk": dict(risk_counts),
        "by_phase": phase_breakdown,
    }


def render_markdown_report(
    tasks: list[dict[str, Any]],
    phases: list[dict[str, Any]],
    metrics: dict[str, Any],
    generated_at: str,
) -> str:
    """Generate a clean Markdown status report computed from live tracker data."""
    lines = [
        "# گزارش وضعیت پروژه investment-antigravity",
        f"- زمان تولید گزارش: `{generated_at}`",
        f"- کل تسک‌ها: `{metrics['total_tasks']}`",
        f"- تکمیل‌شده: `{metrics['done_count']}` (`{metrics['completion_pct']}%`)",
        f"- در انتظار تایید کنترل‌گر: `{metrics['pending_approval_count']}`",
        f"- تسک‌های اولویت P0: `{metrics['p0_count']}`",
        f"- ریسک‌های بالا و بحرانی: `{metrics['high_or_critical_risks']}`",
        "",
        "## پیشرفت به تفکیک فاز",
        "| فاز | عنوان | کل | تکمیل‌شده | در انتظار تایید | درصد پیشرفت |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    for phase in phases:
        pb = metrics["by_phase"][phase["id"]]
        lines.append(
            f"| {phase['code']} | {phase['title']} | {pb['total']} | {pb['done']} | "
            f"{pb['pending_approval']} | {pb['completion_pct']}% |"
        )

    lines.extend(
        [
            "",
            "## فهرست تسک‌های اولویت‌بندی‌شده",
            "| شناسه | فاز | اولویت | وضعیت | ریسک | عنوان |",
            "| :--- | :---: | :---: | :--- | :---: | :--- |",
        ]
    )
    priority_rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    sorted_tasks = sorted(tasks, key=lambda t: (priority_rank.get(t["priority"], 9), t["phase_id"], t["id"]))
    for task in sorted_tasks:
        lines.append(
            f"| {task['id']} | {task['phase_id']} | {task['priority']} | "
            f"{task['status']} | {task['risk_level']} | {task['title']} |"
        )

    return "\n".join(lines) + "\n"
