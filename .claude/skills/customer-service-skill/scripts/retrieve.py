#!/usr/bin/env python3
"""Lightweight local Markdown knowledge-base retrieval with BM25 and keyword matching."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from skill_logging import logger

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

SUPPORTED_EXTENSIONS = {".md", ".markdown"}


class SimpleBM25:
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs: list[dict[str, Any]] = []
        self.doc_lengths: list[int] = []
        self.doc_term_freqs: list[Counter[str]] = []
        self.idf: dict[str, float] = {}
        self.avg_doc_length = 0.0

    def tokenize(self, text: str) -> list[str]:
        text = text.lower()
        tokens = re.findall(r"[a-zA-Z0-9_]+", text)
        chinese_runs = re.findall(r"[一-鿿]+", text)
        for run in chinese_runs:
            tokens.extend(run)
            for size in (2, 3, 4):
                tokens.extend(run[i : i + size] for i in range(0, max(len(run) - size + 1, 0)))
        return tokens

    def add_document(self, content: str, metadata: dict[str, Any]) -> None:
        tokens = self.tokenize(content)
        self.docs.append({"content": content, "metadata": metadata})
        self.doc_term_freqs.append(Counter(tokens))
        self.doc_lengths.append(max(len(tokens), 1))

    def build_index(self) -> None:
        corpus_size = len(self.docs)
        if corpus_size == 0:
            return

        self.avg_doc_length = sum(self.doc_lengths) / corpus_size
        doc_freq: Counter[str] = Counter()
        for term_freq in self.doc_term_freqs:
            doc_freq.update(term_freq.keys())

        self.idf = {
            term: math.log((corpus_size - df + 0.5) / (df + 0.5) + 1)
            for term, df in doc_freq.items()
        }

    def search(self, query: str, top_k: int) -> list[dict[str, Any]]:
        query_tokens = self.tokenize(query)
        scores: list[tuple[int, float]] = []

        for idx, term_freq in enumerate(self.doc_term_freqs):
            score = 0.0
            doc_len = self.doc_lengths[idx]
            for term in query_tokens:
                tf = term_freq.get(term, 0)
                if tf == 0:
                    continue
                denominator = tf + self.k1 * (1 - self.b + self.b * doc_len / self.avg_doc_length)
                score += self.idf.get(term, 0.0) * (tf * (self.k1 + 1) / denominator)
            if score > 0:
                scores.append((idx, score))

        scores.sort(key=lambda item: item[1], reverse=True)
        return [format_result(self.docs[idx], query, score) for idx, score in scores[:top_k]]


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    raw = path.read_text(encoding="utf-8")
    if yaml is None:
        return parse_simple_yaml(raw)
    data = yaml.safe_load(raw) or {}
    if not isinstance(data, dict):
        raise ValueError("config.yml must contain a YAML mapping")
    return expand_env_values(data)


def parse_simple_yaml(raw: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, result)]
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError("Install PyYAML for complex YAML syntax")
        indent = len(line) - len(line.lstrip(" "))
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if value == "":
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = parse_scalar(value)
    return expand_env_values(result)


def parse_scalar(value: str) -> Any:
    if value in {"true", "True"}:
        return True
    if value in {"false", "False"}:
        return False
    if value in {"null", "Null", "~"}:
        return None
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        return value[1:-1]
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


def expand_env_values(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: expand_env_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env_values(v) for v in value]
    if isinstance(value, str):
        return os.path.expandvars(value)
    return value


def resolve_kb_path(config: dict[str, Any], config_path: Path, override: str | None) -> Path:
    raw_path = override or config.get("knowledge_base", {}).get("path")
    if not raw_path:
        raise ValueError("Set knowledge_base.path in config.yml or pass --kb-path")
    path = Path(str(raw_path))
    if not path.is_absolute():
        path = config_path.parent / path
    return path.resolve()


def load_knowledge_base(kb_path: Path) -> list[dict[str, Any]]:
    if not kb_path.exists():
        raise FileNotFoundError(f"Knowledge base path does not exist: {kb_path}")
    if not kb_path.is_dir():
        raise NotADirectoryError(f"Knowledge base path is not a directory: {kb_path}")

    documents: list[dict[str, Any]] = []
    for filepath in sorted(kb_path.rglob("*")):
        if filepath.suffix.lower() not in SUPPORTED_EXTENSIONS or not filepath.is_file():
            continue
        try:
            content = filepath.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            content = filepath.read_text(encoding="utf-8", errors="replace")
        if not content.strip():
            continue
        title = extract_title(content) or filepath.stem
        documents.append(
            {
                "content": content,
                "metadata": {
                    "file": filepath.relative_to(kb_path).as_posix(),
                    "title": title,
                    "path": str(filepath),
                    "size": len(content),
                },
            }
        )
    return documents


def extract_title(content: str) -> str | None:
    match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
    return match.group(1).strip() if match else None


def keyword_search(query: str, documents: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
    keywords = SimpleBM25().tokenize(query)
    scores: list[tuple[int, float]] = []
    for idx, doc in enumerate(documents):
        content = doc["content"].lower()
        score = sum(content.count(keyword.lower()) for keyword in keywords)
        if score > 0:
            scores.append((idx, float(score)))
    scores.sort(key=lambda item: item[1], reverse=True)
    return [format_result(documents[idx], query, score) for idx, score in scores[:top_k]]


def format_result(doc: dict[str, Any], query: str, score: float) -> dict[str, Any]:
    content = doc["content"]
    return {
        "score": round(score, 4),
        "file": doc["metadata"].get("file"),
        "title": doc["metadata"].get("title"),
        "snippet": make_snippet(content, query),
        "content": truncate(content, 1200),
        "metadata": doc["metadata"],
    }


def make_snippet(content: str, query: str, max_length: int = 360) -> str:
    tokens = SimpleBM25().tokenize(query)
    lowered = content.lower()
    positions = [lowered.find(token.lower()) for token in tokens if token and lowered.find(token.lower()) >= 0]
    if not positions:
        return truncate(content, max_length)
    start = max(min(positions) - max_length // 3, 0)
    end = min(start + max_length, len(content))
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(content) else ""
    return prefix + content[start:end].strip() + suffix


def truncate(text: str, max_length: int) -> str:
    text = text.strip()
    return text if len(text) <= max_length else text[:max_length].rstrip() + "..."


def main() -> int:
    parser = argparse.ArgumentParser(description="Retrieve relevant Markdown knowledge-base documents.")
    parser.add_argument("query", help="Query text")
    parser.add_argument("--config", default="config.yml", help="Path to config.yml")
    parser.add_argument("--kb-path", help="Override knowledge_base.path from config.yml")
    parser.add_argument("--top", type=int, default=5, help="Number of results to return")
    parser.add_argument("--method", choices=["bm25", "keyword"], default="bm25")
    args = parser.parse_args()

    try:
        if args.top < 1:
            raise ValueError("--top must be >= 1")
        config_path = Path(args.config).resolve()
        config = load_config(config_path)
        kb_path = resolve_kb_path(config, config_path, args.kb_path)
        documents = load_knowledge_base(kb_path)
        if not documents:
            raise ValueError(f"No Markdown documents found under: {kb_path}")

        if args.method == "bm25":
            bm25 = SimpleBM25()
            for doc in documents:
                bm25.add_document(doc["content"], doc["metadata"])
            bm25.build_index()
            results = bm25.search(args.query, args.top)
        else:
            results = keyword_search(args.query, documents, args.top)

        print(json.dumps({"query": args.query, "method": args.method, "knowledge_base": str(kb_path), "total_docs": len(documents), "results": results}, ensure_ascii=False, indent=2))
        logger.log_retrieval(args.query, method=args.method, total_docs=len(documents), hit_count=len(results))

        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        logger.log_retrieval("", error=str(exc), success=False)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())