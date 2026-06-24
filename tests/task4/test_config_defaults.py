from __future__ import annotations

from task4_insurance.config import AppConfig
from task4_insurance.rules import AuditLog


def test_default_flags_are_enabled():
    cfg = AppConfig.default(domain="insurance")
    assert cfg.enable_refine is True
    assert cfg.enable_fact_cache is True
    assert cfg.refine_max_pages == 6
    assert cfg.refine_max_chars == 8000


def test_audit_log_dataclass_defaults():
    log = AuditLog()
    assert log.triggers == ()
    assert log.refine_added_pages == {}
    assert log.gate_decisions == ()
    assert log.fact_cache_hits == ()


def test_audit_log_is_frozen():
    log = AuditLog()
    try:
        log.triggers = ("forbidden",)  # type: ignore[misc]
    except Exception:
        return
    raise AssertionError("AuditLog should be frozen")
