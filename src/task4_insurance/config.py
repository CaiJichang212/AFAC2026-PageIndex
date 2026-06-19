from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .domains import DomainSpec, domain_pdf_path, get_domain_spec


DEFAULT_MODEL = "ark-code-latest"
DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/coding/v3"
DEFAULT_API_KEY_ENV = "ARK_API_KEY"


@dataclass(frozen=True)
class AppConfig:
    repo_root: Path
    questions_path: Path
    raw_insurance_dir: Path
    processed_root: Path
    pageindex_source_dir: Path
    pageindex_workspace: Path
    pageindex_manifest_path: Path
    task_runs_root: Path
    domain: str = "insurance"
    split: str = "A"
    domain_spec: DomainSpec | None = None
    raw_doc_dir: Path | None = None
    model_name: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    api_key_env: str = DEFAULT_API_KEY_ENV

    @classmethod
    def default(
        cls,
        *,
        domain: str = "insurance",
        model_name: str | None = None,
        base_url: str | None = None,
        api_key_env: str | None = None,
    ) -> "AppConfig":
        spec = get_domain_spec(domain)
        repo_root = Path(__file__).resolve().parents[2]
        processed_root = repo_root / "data" / "processed_data"
        pageindex_root = processed_root / "pageindex"
        raw_root = repo_root / "data" / "public_dataset_upload" / "raw"
        raw_doc_dir = raw_root / spec.raw_subdir
        return cls(
            repo_root=repo_root,
            domain=domain,
            split=spec.split,
            domain_spec=spec,
            questions_path=repo_root
            / "data"
            / "public_dataset_upload"
            / "questions"
            / "group_a"
            / spec.questions_filename,
            raw_doc_dir=raw_doc_dir,
            raw_insurance_dir=raw_root / "insurance",
            processed_root=processed_root,
            pageindex_source_dir=repo_root / "open_projects" / "PageIndex",
            pageindex_workspace=pageindex_root / spec.pageindex_workspace_name,
            pageindex_manifest_path=pageindex_root / spec.pageindex_manifest_name,
            task_runs_root=processed_root / spec.run_subdir,
            model_name=model_name or os.getenv("TASK4_MODEL", DEFAULT_MODEL),
            base_url=base_url or os.getenv("TASK4_BASE_URL", DEFAULT_BASE_URL),
            api_key_env=api_key_env or os.getenv("TASK4_API_KEY_ENV", DEFAULT_API_KEY_ENV),
        )

    @property
    def pageindex_model(self) -> str:
        if "/" in self.model_name:
            return self.model_name
        return f"openai/{self.model_name}"

    def api_key(self) -> str:
        key = os.getenv(self.api_key_env)
        if not key:
            raise RuntimeError(f"Missing API key environment variable: {self.api_key_env}")
        return key

    def configure_openai_compatible_env(self) -> None:
        key = self.api_key()
        os.environ.setdefault("OPENAI_API_KEY", key)
        os.environ.setdefault("OPENAI_BASE_URL", self.base_url)
        os.environ.setdefault("OPENAI_API_BASE", self.base_url)


def iter_insurance_doc_ids() -> Iterator[str]:
    for doc_id in range(1, 17):
        yield str(doc_id)


def insurance_pdf_path(config: AppConfig, doc_id: str) -> Path:
    allowed = set(iter_insurance_doc_ids())
    if doc_id not in allowed:
        raise ValueError(f"Insurance doc_id {doc_id!r} is outside allowed range 1-16")
    if config.domain == "insurance" and config.domain_spec is not None:
        return domain_pdf_path(config, doc_id)
    return config.raw_insurance_dir / f"{doc_id}.pdf"
