"""Explicit result projection; output is local unless separately approved."""

from genesis.memory.privacy import redact
from genesis.presentation import terminal_text

STATUSES = {
    "success",
    "failed",
    "resource_limit",
    "cpu_limit",
    "output_limit",
    "timeout",
    "cancelled",
    "sandbox_unavailable",
    "measurement_unavailable",
}


def confirmed_receipt(receipt: dict) -> dict | None:
    status = receipt.get("status")
    cleanup = receipt.get("cleanup")
    if not isinstance(status, str) or status not in STATUSES:
        return None
    if cleanup != "cgroup_removed" and not (cleanup == "not_started" and status == "cancelled"):
        return None
    if status == "success" and (
        type(receipt.get("exit_code")) is not int or receipt["exit_code"] != 0
    ):
        return None
    result = {"status": status, "cleanup": cleanup}
    for key in ("exit_code", "wall_ms", "cpu_usec", "memory_peak_bytes"):
        value = receipt.get(key)
        result[key] = value if type(value) is int else None
    result["truncated"] = receipt.get("truncated") is True
    for key in ("stdout", "stderr"):
        value = receipt.get(key)
        result[key] = redact(terminal_text(value[:8192])) if isinstance(value, str) else ""
    return result


def provider_result(result: dict, *, share: bool = False) -> dict:
    """Without consent, return only the outcome category, not metrics or text."""
    local = confirmed_receipt(result)
    if local is None:
        return {"status": "uncertain"}
    return (
        {"status": local["status"], "untrusted_data": local}
        if share
        else {"status": local["status"], "output_shared": False}
    )
