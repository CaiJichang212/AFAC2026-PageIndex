from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from task4_insurance.config import AppConfig, insurance_pdf_path
from task4_insurance.domains import (
    DomainSpec,
    domain_pdf_path,
    get_domain_spec,
    iter_domain_doc_ids,
    supported_domains,
)


@dataclass
class _FakeDomainConfig:
    domain: str
    raw_doc_dir: Path
    domain_spec: DomainSpec


EXPECTED_FINANCIAL_DOC_IDS = [
    "annual_byd_2024_report",
    "annual_byd_2025_report",
    "annual_catl_2024_report",
    "annual_catl_2025_report",
    "annual_chinamobile_2025_report",
    "annual_cmb_2025_report",
    "annual_cscec_2024_report",
    "annual_cscec_2025_report",
    "annual_midea_2024_report",
    "annual_midea_2025_report",
]


def test_supported_domains_lists_insurance_and_financial_reports():
    assert supported_domains() == ("insurance", "financial_reports")


def test_default_app_config_uses_insurance_paths():
    cfg = AppConfig.default()

    assert cfg.domain == "insurance"
    assert cfg.split == "A"
    assert cfg.questions_path.name == "insurance_questions.json"
    assert cfg.raw_doc_dir is not None
    assert cfg.raw_doc_dir.name == "insurance"
    assert cfg.pageindex_workspace.name == "insurance_workspace"
    assert cfg.pageindex_manifest_path.name == "insurance_manifest.json"
    assert "task4_insurance/runs" in cfg.task_runs_root.as_posix()


def test_default_app_config_for_financial_reports_paths():
    cfg = AppConfig.default(domain="financial_reports")

    assert cfg.domain == "financial_reports"
    assert cfg.split == "A"
    assert cfg.questions_path.name == "financial_reports_questions.json"
    assert cfg.raw_doc_dir is not None
    assert cfg.raw_doc_dir.parent.name == "raw"
    assert cfg.raw_doc_dir.name == "financial_reports"
    assert cfg.pageindex_workspace.name == "financial_reports_workspace"
    assert cfg.pageindex_manifest_path.name == "financial_reports_manifest.json"
    assert "task4_financial_reports/runs" in cfg.task_runs_root.as_posix()


def test_domain_pdf_path_resolves_existing_financial_report():
    cfg = AppConfig.default(domain="financial_reports")

    path = domain_pdf_path(cfg, "annual_byd_2024_report")

    assert path.exists()
    assert path.suffix.lower() == ".pdf"
    assert path.stem == "annual_byd_2024_report"


def test_domain_pdf_path_raises_for_missing_financial_report():
    cfg = AppConfig.default(domain="financial_reports")

    with pytest.raises(ValueError) as exc_info:
        domain_pdf_path(cfg, "missing_report")

    assert "missing_report" in str(exc_info.value)


def test_iter_domain_doc_ids_for_financial_reports_is_sorted():
    cfg = AppConfig.default(domain="financial_reports")

    doc_ids = list(iter_domain_doc_ids(cfg))

    assert doc_ids == EXPECTED_FINANCIAL_DOC_IDS


def test_insurance_pdf_path_still_resolves_to_raw_insurance():
    cfg = AppConfig.default()

    path = insurance_pdf_path(cfg, "1")

    assert path.name == "1.pdf"
    assert path.parent.name == "insurance"
    assert path.exists()


def test_importing_domains_does_not_pull_in_app_config():
    sys.modules.pop("task4_insurance.config", None)
    sys.modules.pop("task4_insurance.domains", None)
    sys.modules.pop("task4_insurance", None)

    assert "task4_insurance.config" not in sys.modules

    try:
        importlib.import_module("task4_insurance.domains")

        assert "task4_insurance.config" not in sys.modules
    finally:
        importlib.import_module("task4_insurance.config")
        importlib.import_module("task4_insurance.domains")


def test_domain_pdf_path_rejects_duplicate_stems(tmp_path, monkeypatch):
    import task4_insurance.domains as domains_module

    raw_dir = tmp_path
    fake_config = _FakeDomainConfig(
        domain="financial_reports",
        raw_doc_dir=raw_dir,
        domain_spec=get_domain_spec("financial_reports"),
    )

    monkeypatch.setattr(
        domains_module,
        "_scan_pdf_files",
        lambda _raw_dir: [Path("foo.pdf"), Path("foo.PDF")],
    )

    with pytest.raises(ValueError, match="Duplicate"):
        domains_module.domain_pdf_path(fake_config, "foo")


def test_financial_pageindex_workspace_path_is_isolated_from_insurance():
    from task4_insurance.config import AppConfig

    insurance = AppConfig.default()
    financial = AppConfig.default(domain="financial_reports")

    assert insurance.pageindex_workspace != financial.pageindex_workspace
    assert insurance.pageindex_manifest_path != financial.pageindex_manifest_path
