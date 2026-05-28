import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


class QueryLogger:
    """Log every SQL and knowledge-base query plus its result for audit and debugging."""

    def __init__(self, log_file: str = "query_logs.json", max_size_mb: int = 10):
        log_dir = Path(__file__).parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = log_dir / log_file
        self.max_size = max_size_mb * 1024 * 1024

    def _rotate_if_needed(self) -> None:
        if not self.log_file.exists():
            return
        if self.log_file.stat().st_size >= self.max_size:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = self.log_file.with_suffix(f".{timestamp}.json")
            self.log_file.rename(backup)

    def _write_log(self, log_entry: dict[str, Any]) -> None:
        self._rotate_if_needed()
        existing: list[dict[str, Any]] = []
        if self.log_file.exists() and self.log_file.stat().st_size > 0:
            try:
                data = json.loads(self.log_file.read_text(encoding="utf-8"))
                existing = data if isinstance(data, list) else [data]
            except (json.JSONDecodeError, ValueError):
                existing = []
        existing.append(log_entry)
        self.log_file.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")

    def log_sql(self, sql: str, params: Optional[dict[str, Any]] = None, row_count: int = 0, success: bool = True, error: str = "", **kwargs: Any) -> None:
        self._write_log({
            "timestamp": datetime.now().isoformat(),
            "type": "sql_query",
            "sql": sql,
            "params": params or {},
            "row_count": row_count,
            "success": success,
            "error": error,
            **kwargs,
        })

    def log_retrieval(self, query: str, method: str = "bm25", total_docs: int = 0, hit_count: int = 0, success: bool = True, error: str = "", **kwargs: Any) -> None:
        self._write_log({
            "timestamp": datetime.now().isoformat(),
            "type": "kb_retrieval",
            "query": query,
            "method": method,
            "total_docs": total_docs,
            "hit_count": hit_count,
            "success": success,
            "error": error,
            **kwargs,
        })


logger = QueryLogger()