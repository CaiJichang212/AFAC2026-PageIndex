from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Mapping, Protocol, TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - import only for type checking
    from .config import AppConfig  # noqa: F401


@dataclass(frozen=True)
class DomainSpec:
    name: str
    split: str
    questions_filename: str
    raw_subdir: str
    run_subdir: str
    pageindex_workspace_name: str
    pageindex_manifest_name: str
    doc_id_strategy: str          # "insurance_range" or "pdf_stem"
    retrieval_profile: str        # "insurance" or "financial_reports"
    audit_profile: str            # "insurance" or "financial_reports"
    default_per_doc_limit: int
    summary_keywords: tuple[str, ...]


class DomainConfig(Protocol):
    domain: str
    raw_doc_dir: Path
    domain_spec: DomainSpec


_INSURANCE_SUMMARY_KEYWORDS: tuple[str, ...] = (
    "借款",
    "保单贷款",
    "现金价值",
    "个人账户价值",
    "退保费用",
    "费用补偿",
    "补偿原则",
    "责任免除",
    "免赔额",
    "有效客票",
    "营运交通工具",
    "交通工具内",
    "个人养老金",
)


_FINANCIAL_REPORTS_SUMMARY_KEYWORDS: tuple[str, ...] = (
    "营业收入",
    "营业总收入",
    "归属于上市公司股东的净利润",
    "归母净利润",
    "经营活动产生的现金流量净额",
    "研发投入",
    "研发费用",
    "现金分红",
    "每10股派发",
    "利润分配预案",
    "股份回购",
    "主要会计数据和财务指标",
    "现金流量表",
    "合并现金流量表",
    "利润分配",
    "比亚迪",
    "宁德时代",
    "中国建筑",
    "美的集团",
    "中国移动",
    "招商银行",
)


_DOMAIN_REGISTRY: Mapping[str, DomainSpec] = {
    "insurance": DomainSpec(
        name="insurance",
        split="A",
        questions_filename="insurance_questions.json",
        raw_subdir="insurance",
        run_subdir="task4_insurance/runs",
        pageindex_workspace_name="insurance_workspace",
        pageindex_manifest_name="insurance_manifest.json",
        doc_id_strategy="insurance_range",
        retrieval_profile="insurance",
        audit_profile="insurance",
        default_per_doc_limit=4,
        summary_keywords=_INSURANCE_SUMMARY_KEYWORDS,
    ),
    "financial_reports": DomainSpec(
        name="financial_reports",
        split="A",
        questions_filename="financial_reports_questions.json",
        raw_subdir="financial_reports",
        run_subdir="task4_financial_reports/runs",
        pageindex_workspace_name="financial_reports_workspace",
        pageindex_manifest_name="financial_reports_manifest.json",
        doc_id_strategy="pdf_stem",
        retrieval_profile="financial_reports",
        audit_profile="financial_reports",
        default_per_doc_limit=7,
        summary_keywords=_FINANCIAL_REPORTS_SUMMARY_KEYWORDS,
    ),
}


SUPPORTED_DOMAIN_NAMES: tuple[str, ...] = ("insurance", "financial_reports")


def supported_domains() -> tuple[str, ...]:
    return SUPPORTED_DOMAIN_NAMES


def get_domain_spec(domain: str) -> DomainSpec:
    try:
        return _DOMAIN_REGISTRY[domain]
    except KeyError:
        raise ValueError(
            f"Unknown domain {domain!r}; supported domains: {SUPPORTED_DOMAIN_NAMES}"
        ) from None


def _scan_pdf_files(raw_dir: Path) -> list[Path]:
    if not raw_dir.exists():
        return []
    return [
        p
        for p in raw_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".pdf"
    ]


def iter_domain_doc_ids(config: "DomainConfig") -> Iterator[str]:
    strategy = config.domain_spec.doc_id_strategy
    if strategy == "insurance_range":
        for doc_id in range(1, 17):
            yield str(doc_id)
        return
    if strategy == "pdf_stem":
        raw_dir = config.raw_doc_dir
        stems: dict[str, Path] = {}
        for path in _scan_pdf_files(raw_dir):
            stem = path.stem
            if stem in stems:
                raise ValueError(
                    f"Duplicate doc_id {stem!r} found in {raw_dir}: "
                    f"{stems[stem].name} and {path.name}"
                )
            stems[stem] = path
        for stem in sorted(stems):
            yield stem
        return
    raise ValueError(
        f"Unknown doc_id_strategy {strategy!r} for domain {config.domain_spec.name!r}"
    )


def domain_pdf_path(config: "DomainConfig", doc_id: str) -> Path:
    strategy = config.domain_spec.doc_id_strategy
    if strategy == "insurance_range":
        allowed = {str(i) for i in range(1, 17)}
        if doc_id not in allowed:
            raise ValueError(
                f"Insurance doc_id {doc_id!r} is outside allowed range 1-16"
            )
        return config.raw_doc_dir / f"{doc_id}.pdf"
    if strategy == "pdf_stem":
        raw_dir = config.raw_doc_dir
        matches = [p for p in _scan_pdf_files(raw_dir) if p.stem == doc_id]
        if len(matches) > 1:
            raise ValueError(
                f"Duplicate doc_id {doc_id!r} in {raw_dir}: "
                f"{[m.name for m in matches]}"
            )
        if not matches:
            raise ValueError(
                f"Domain {config.domain_spec.name!r}: doc_id {doc_id!r} "
                f"has no matching PDF in {raw_dir}"
            )
        return matches[0]
    raise ValueError(
        f"Unknown doc_id_strategy {strategy!r} for domain {config.domain_spec.name!r}"
    )
