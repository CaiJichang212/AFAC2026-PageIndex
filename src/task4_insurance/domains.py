from __future__ import annotations

import json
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
    doc_id_strategy: str          # "insurance_range" / "pdf_stem" / "question_referenced_mixed"
    retrieval_profile: str        # e.g. "insurance", "financial_reports", ...
    audit_profile: str            # e.g. "insurance", "financial_reports", "generic"
    default_per_doc_limit: int
    summary_keywords: tuple[str, ...]


class DomainConfig(Protocol):
    domain: str
    raw_doc_dir: Path
    domain_spec: DomainSpec
    questions_path: Path
    split: str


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


_FINANCIAL_CONTRACTS_SUMMARY_KEYWORDS: tuple[str, ...] = (
    "合同",
    "协议",
    "甲方",
    "乙方",
    "标的",
    "金额",
    "利率",
    "期限",
    "违约",
    "争议解决",
    "保证金",
    "担保",
)


_REGULATORY_SUMMARY_KEYWORDS: tuple[str, ...] = (
    "中华人民共和国",
    "中国人民银行",
    "国家金融监督管理总局",
    "中国证券监督管理委员会",
    "管理办法",
    "实施细则",
    "反洗钱",
    "受益所有人",
    "尽职调查",
    "数据安全",
    "客户身份",
    "处罚",
)


_RESEARCH_SUMMARY_KEYWORDS: tuple[str, ...] = (
    "投资评级",
    "目标价",
    "盈利预测",
    "营业收入",
    "归母净利润",
    "毛利率",
    "PE",
    "EPS",
    "风险提示",
    "覆盖",
    "买入",
    "增持",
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
        default_per_doc_limit=6,
        summary_keywords=_FINANCIAL_REPORTS_SUMMARY_KEYWORDS,
    ),
    "financial_contracts": DomainSpec(
        name="financial_contracts",
        split="A",
        questions_filename="financial_contracts_questions.json",
        raw_subdir="financial_contracts",
        run_subdir="task4_financial_contracts/runs",
        pageindex_workspace_name="financial_contracts_workspace",
        pageindex_manifest_name="financial_contracts_manifest.json",
        doc_id_strategy="pdf_stem",
        retrieval_profile="financial_contracts",
        audit_profile="generic",
        default_per_doc_limit=5,
        summary_keywords=_FINANCIAL_CONTRACTS_SUMMARY_KEYWORDS,
    ),
    "regulatory": DomainSpec(
        name="regulatory",
        split="A",
        questions_filename="regulatory_questions.json",
        raw_subdir="regulatory",
        run_subdir="task4_regulatory/runs",
        pageindex_workspace_name="regulatory_workspace",
        pageindex_manifest_name="regulatory_manifest.json",
        doc_id_strategy="question_referenced_mixed",
        retrieval_profile="regulatory",
        audit_profile="generic",
        default_per_doc_limit=5,
        summary_keywords=_REGULATORY_SUMMARY_KEYWORDS,
    ),
    "research": DomainSpec(
        name="research",
        split="A",
        questions_filename="research_questions.json",
        raw_subdir="research",
        run_subdir="task4_research/runs",
        pageindex_workspace_name="research_workspace",
        pageindex_manifest_name="research_manifest.json",
        doc_id_strategy="pdf_stem",
        retrieval_profile="research",
        audit_profile="generic",
        default_per_doc_limit=6,
        summary_keywords=_RESEARCH_SUMMARY_KEYWORDS,
    ),
}


SUPPORTED_DOMAIN_NAMES: tuple[str, ...] = (
    "insurance",
    "financial_reports",
    "financial_contracts",
    "regulatory",
    "research",
)


# Domain priors used as last-resort fallback for TF questions whose evidence
# is entirely "unknown" after refine + self_check + repair. Picked from the
# 2026-06-24 pipeline overhaul diagnosis: insurance / financial_contracts tend
# to test "必备条款是否存在" (lean A=正确), the other three lean towards
# "否定陷阱" (lean B=错误).
_TF_DOMAIN_PRIORS: Mapping[str, str] = {
    "insurance": "A",
    "financial_contracts": "A",
    "regulatory": "B",
    "financial_reports": "B",
    "research": "B",
}


def tf_domain_prior(domain: str) -> str:
    """Return the fallback TF answer letter ('A'|'B') for the given domain."""

    return _TF_DOMAIN_PRIORS.get(domain, "B")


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
    if strategy == "question_referenced_mixed":
        # Lazy import to avoid a circular dependency: document_sources is
        # designed not to import this module at import time.
        from . import document_sources

        raw_questions = json.loads(
            config.questions_path.read_text(encoding="utf-8")
        )
        if not isinstance(raw_questions, list):
            raise ValueError(
                f"Question file must contain a list: {config.questions_path}"
            )

        seen: set[str] = set()
        ordered: list[str] = []
        for item in raw_questions:
            if (
                str(item.get("domain", "")) != config.domain
                or str(item.get("split", "")) != config.split
            ):
                continue
            for doc_id in item.get("doc_ids", []):
                doc_id_str = str(doc_id)
                if doc_id_str in seen:
                    continue
                seen.add(doc_id_str)
                ordered.append(doc_id_str)

        for doc_id in sorted(ordered):
            # Validate that each doc_id can be resolved against the raw
            # corpus; resolve_document_source raises ValueError otherwise.
            document_sources.resolve_document_source(config, doc_id)
            yield doc_id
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
