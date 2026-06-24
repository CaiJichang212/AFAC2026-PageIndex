from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .agent import AnswerResult, OpenAICompatibleLLM, TokenUsage, answer_question
from .audit import AuditWriter
from .config import AppConfig
from .domains import iter_domain_doc_ids, supported_domains, tf_domain_prior
from .fact_cache import FactCache
from .pageindex_adapter import PageIndexAdapter
from .question_loader import Question, load_questions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Task4 PageIndex multi-domain QA pipeline. "
            "Supported document sources: insurance, financial_reports, "
            "financial_contracts, regulatory, research."
        )
    )
    parser.add_argument("--model", default=None, help="OpenAI-compatible model name; defaults to docs/模型配置.md")
    parser.add_argument("--base-url", default=None, help="OpenAI-compatible base URL")
    parser.add_argument("--api-key-env", default=None, help="Environment variable name for API key")
    parser.add_argument(
        "--no-refine",
        dest="enable_refine",
        action="store_false",
        default=True,
        help="Disable second-pass refine retrieval (Stage 1 ablation)",
    )
    parser.add_argument(
        "--no-fact-cache",
        dest="enable_fact_cache",
        action="store_false",
        default=True,
        help="Disable cross-question fact cache (Stage 1 ablation)",
    )
    parser.add_argument(
        "--domain",
        choices=supported_domains(),
        default="insurance",
        help=(
            "Question domain to operate on (default: insurance). "
            "Available: insurance, financial_reports, financial_contracts, "
            "regulatory, research."
        ),
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser(
        "prepare-index",
        help="Build or reuse PageIndex cache for the active domain (any of the 5 supported document sources)",
    )
    prepare.add_argument("--force", action="store_true", help="Re-index all source documents in the active domain")

    run_a = subparsers.add_parser(
        "run-a",
        help="Answer all A-list questions for the active domain (any of the 5 supported document sources)",
    )
    run_a.add_argument("--run-id", default=None, help="Run directory name under the active domain's runs root")
    run_a.add_argument("--force-index", action="store_true", help="Re-index PDFs before answering")
    run_a.add_argument("--qids", nargs="+", default=None, help="Optional subset of question ids to run")
    run_a.add_argument("--limit", type=int, default=None, help="Optional max number of filtered questions to run")

    inspect = subparsers.add_parser("inspect-question", help="Run one question and print its audited result")
    inspect.add_argument("qid", help="Question id, e.g. ins_a_001")
    inspect.add_argument("--run-id", default=None, help="Run directory name")
    inspect.add_argument("--force-index", action="store_true", help="Re-index PDFs before answering")

    args = parser.parse_args(argv)
    config = AppConfig.default(
        domain=args.domain,
        model_name=args.model,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
    )
    config = replace(
        config,
        enable_refine=bool(args.enable_refine),
        enable_fact_cache=bool(args.enable_fact_cache),
    )

    if args.command == "prepare-index":
        return _prepare_index(config, force=args.force)
    if args.command == "run-a":
        return _run_questions(config, run_id=args.run_id, force_index=args.force_index, qids=args.qids, limit=args.limit)
    if args.command == "inspect-question":
        return _inspect_question(config, qid=args.qid, run_id=args.run_id, force_index=args.force_index)
    parser.error(f"Unknown command: {args.command}")
    return 2


def _prepare_index(config: AppConfig, *, force: bool = False) -> int:
    adapter = PageIndexAdapter(config)
    started = time.perf_counter()
    manifest = adapter.prepare_index(force=force)
    elapsed = time.perf_counter() - started
    print(
        json.dumps(
            {
                "domain": config.domain,
                "manifest": str(config.pageindex_manifest_path),
                "documents": len(manifest["documents"]),
                "seconds": elapsed,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _run_questions(
    config: AppConfig,
    *,
    run_id: str | None = None,
    force_index: bool = False,
    qids: list[str] | None = None,
    limit: int | None = None,
) -> int:
    questions = load_questions(config)
    questions = _filter_questions(questions, qids=qids, limit=limit, config=config)
    run_dir = _run_dir(config, run_id)
    audit = AuditWriter(run_dir)
    audit.write_meta(_run_meta(config, run_dir, len(questions)))

    adapter = PageIndexAdapter(config)
    doc_order = {doc_id: index for index, doc_id in enumerate(iter_domain_doc_ids(config))}
    all_doc_ids = sorted(
        {doc_id for question in questions for doc_id in question.doc_ids},
        key=lambda doc_id: (doc_order.get(doc_id, len(doc_order)), doc_id),
    )
    _timed(audit, "summary", "prepare_index", lambda: adapter.prepare_index(force=force_index, doc_ids=all_doc_ids))
    llm = OpenAICompatibleLLM(config)
    fact_cache = FactCache(config.domain) if config.enable_fact_cache else None

    for question in questions:
        _answer_one(question, adapter, llm, audit, config=config, fact_cache=fact_cache)
    audit.write_answer_csv()
    print(json.dumps({"run_dir": str(run_dir), "answer_csv": str(run_dir / "answer.csv")}, ensure_ascii=False, indent=2))
    return 0


def _inspect_question(config: AppConfig, *, qid: str, run_id: str | None = None, force_index: bool = False) -> int:
    questions = load_questions(config)
    question_by_id = {question.qid: question for question in questions}
    if qid not in question_by_id:
        raise KeyError(f"Unknown {config.domain} {config.split}-list qid: {qid}")

    run_dir = _run_dir(config, run_id) / qid
    audit = AuditWriter(run_dir)
    audit.write_meta(_run_meta(config, run_dir, 1))
    adapter = PageIndexAdapter(config)
    _timed(audit, qid, "prepare_index", lambda: adapter.prepare_index(force=force_index, doc_ids=question_by_id[qid].doc_ids))
    llm = OpenAICompatibleLLM(config)
    fact_cache = FactCache(config.domain) if config.enable_fact_cache else None

    result = _answer_one(question_by_id[qid], adapter, llm, audit, config=config, fact_cache=fact_cache)
    audit.write_answer_csv()
    print(json.dumps({"qid": qid, "answer": result.answer, "run_dir": str(run_dir), "usage": result.usage.asdict()}, ensure_ascii=False, indent=2))
    return 0


def _answer_one(
    question: Question,
    adapter: PageIndexAdapter,
    llm: OpenAICompatibleLLM,
    audit: AuditWriter,
    *,
    config: AppConfig | None = None,
    fact_cache: FactCache | None = None,
):
    started = time.perf_counter()
    try:
        result = answer_question(
            question,
            adapter.scoped(question.doc_ids),
            llm,
            config=config,
            fact_cache=fact_cache,
        )
    except Exception as exc:
        # 兜底：写入 errors.jsonl 后构造完整 fallback AnswerResult；绝不再抛。
        audit.record_error(question.qid, "answer_question", repr(exc))
        result = _fallback_answer_result(
            question, exc, llm_model_name=getattr(llm, "model_name", "")
        )
        audit.record_result(result)
        audit.record_timing(question.qid, "answer_question", time.perf_counter() - started)
        return result
    audit.record_timing(question.qid, "answer_question", time.perf_counter() - started)

    audit.record_result(result)
    for call in result.model_calls:
        audit.record_usage(question.qid, call["stage"], call.get("model", ""), call["usage"])
    return result


def _fallback_answer_result(
    question: Question,
    exc: Exception,
    *,
    llm_model_name: str = "",
) -> AnswerResult:
    """Construct a full AnswerResult to keep evidence.jsonl schema intact when
    answer_question raises. Never invents content beyond the question itself.
    """

    if question.answer_format == "tf":
        fallback_answer = tf_domain_prior(question.domain)
    elif question.answer_format == "mcq":
        fallback_answer = "A"
    else:
        fallback_answer = ""

    evidence = {
        "question": {
            "qid": question.qid,
            "domain": question.domain,
            "split": question.split,
            "question": question.question,
            "options": question.options,
            "answer_format": question.answer_format,
            "type": question.type,
            "doc_ids": question.doc_ids,
        },
        "page_selections": [],
        "retrieval_reasons": [],
        "pages": [],
        "option_judgements": {
            letter: {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""}
            for letter in question.options
        },
        "evidence_refs": [],
        "calculation": "",
        "confidence": "low",
        "rule_issues": [],
        "final_statuses": {letter: "unknown" for letter in question.options},
        "audit_log": {
            "triggers": ("cli_fallback",),
            "refine_added_pages": {},
            "gate_decisions": (f"cli_fallback→{fallback_answer or '<empty>'}",),
            "fact_cache_hits": (),
        },
        "fallback_reason": repr(exc),
    }
    return AnswerResult(
        qid=question.qid,
        answer=fallback_answer,
        usage=TokenUsage(),
        evidence=evidence,
        raw_response={"fallback": True, "reason": repr(exc)},
        model_calls=[],
    )


def _timed(audit: AuditWriter, qid: str, stage: str, fn):
    started = time.perf_counter()
    try:
        return fn()
    except Exception as exc:
        audit.record_error(qid, stage, repr(exc))
        raise
    finally:
        audit.record_timing(qid, stage, time.perf_counter() - started)


def _run_dir(config: AppConfig, run_id: str | None) -> Path:
    if not run_id:
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    return config.task_runs_root / run_id


def _run_meta(config: AppConfig, run_dir: Path, question_count: int) -> dict[str, str | int]:
    return {
        "model": config.model_name,
        "base_url": config.base_url,
        "api_key_env": config.api_key_env,
        "questions_path": str(config.questions_path),
        "raw_doc_dir": str(config.raw_doc_dir),
        "pageindex_source_dir": str(config.pageindex_source_dir),
        "pageindex_workspace": str(config.pageindex_workspace),
        "pageindex_manifest_path": str(config.pageindex_manifest_path),
        "run_dir": str(run_dir),
        "domain": config.domain,
        "split": config.split,
        "question_count": question_count,
    }


def _filter_questions(
    questions: list[Question],
    *,
    qids: list[str] | None,
    limit: int | None,
    config: AppConfig,
) -> list[Question]:
    filtered = questions
    if qids:
        qid_set = set(qids)
        known_qids = {question.qid for question in questions}
        unknown_qids = [qid for qid in qids if qid not in known_qids]
        if unknown_qids:
            raise KeyError(
                f"Unknown {config.domain} {config.split}-list qid(s): {', '.join(unknown_qids)}"
            )
        filtered = [question for question in questions if question.qid in qid_set]
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be a positive integer")
        filtered = filtered[:limit]
    return filtered


if __name__ == "__main__":
    raise SystemExit(main())
