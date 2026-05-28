#!/usr/bin/env python3
"""Execute and generate read-only SQL using database settings from config.yml."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote_plus, urlparse
from skill_logging import logger

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

BLOCKED_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|UPSERT|REPLACE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|CALL|EXEC|EXECUTE|VACUUM|ANALYZE|ATTACH|DETACH|PRAGMA)\b",
    re.IGNORECASE,
)
SUSPICIOUS_SQL_PATTERN = re.compile(
    r"(--|/\*|\*/|\bUNION\b|\bSLEEP\s*\(|\bBENCHMARK\s*\(|\bLOAD_FILE\s*\(|\bINTO\s+OUTFILE\b|\bINTO\s+DUMPFILE\b|\bINFORMATION_SCHEMA\b|\bMYSQL\b|\bPERFORMANCE_SCHEMA\b|\bSYS\b|\b(?:OR|AND)\s+['\"]?\w+['\"]?\s*=\s*['\"]?\w+['\"]?)",
    re.IGNORECASE,
)
IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
CONFIG_TABLE_NAME = "mysql_table_connfig"
CONFIG_TABLE_FIELDS = {
    "id",
    "table_name",
    "field_name",
    "field_type",
    "role_rule",
    "rec_flag",
    "table_name_comment",
    "field_name_comment",
}


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    raw = path.read_text(encoding="utf-8")
    if yaml is not None:
        data = yaml.safe_load(raw) or {}
    else:
        data = parse_simple_yaml(raw)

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

    return result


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


def normalize_sql(sql: str) -> str:
    sql = sql.strip()
    sql = re.sub(r"--.*?$", "", sql, flags=re.MULTILINE)
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL)
    sql = sql.strip()
    if sql.endswith(";"):
        sql = sql[:-1].strip()
    return sql


def validate_read_only_sql(sql: str) -> str:
    normalized = normalize_sql(sql)
    if not normalized:
        raise ValueError("SQL is empty")
    if ";" in normalized:
        raise ValueError("Only one SQL statement is allowed")
    if not re.match(r"^(SELECT|WITH)\b", normalized, re.IGNORECASE):
        raise ValueError("Only SELECT or WITH queries are allowed")
    if BLOCKED_SQL_PATTERN.search(normalized):
        raise ValueError("SQL contains a blocked non-read-only keyword")
    if SUSPICIOUS_SQL_PATTERN.search(normalized) or has_tautology_predicate(normalized):
        raise ValueError("SQL contains suspicious injection-like syntax")
    return normalized


def has_tautology_predicate(sql: str) -> bool:
    return bool(re.search(r"(?:WHERE|OR|AND)\s+(['\"]?)([A-Za-z0-9_]+)\1\s*=\s*(['\"]?)\2\3", sql, re.IGNORECASE))


def validate_identifier(identifier: str) -> str:
    if not IDENTIFIER_PATTERN.fullmatch(identifier):
        raise ValueError(f"Invalid SQL identifier: {identifier}")
    return identifier


def split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def load_params(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("--params must be a JSON object")
    return data


def normalize_db_config(db_config: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(db_config)
    url = str(normalized.get("url", ""))
    if url.startswith("jdbc:mysql://"):
        normalized["type"] = "mysql"
        normalized["url"] = jdbc_mysql_to_sqlalchemy_url(url, normalized)
    return normalized


def jdbc_mysql_to_sqlalchemy_url(url: str, db_config: dict[str, Any]) -> str:
    parsed = urlparse(url.replace("jdbc:mysql://", "mysql://", 1))
    username = db_config.get("username") or parsed.username or ""
    password = db_config.get("password") or parsed.password or ""
    auth = ""
    if username:
        auth = quote_plus(str(username))
        if password:
            auth += f":{quote_plus(str(password))}"
        auth += "@"
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    charset = query.get("characterEncoding") or query.get("characterSetResults") or "utf8mb4"
    if charset.lower().replace("-", "") == "utf8":
        charset = "utf8mb4"
    return f"mysql+pymysql://{auth}{parsed.hostname}:{parsed.port or 3306}{parsed.path}?charset={charset}"


def connect_sqlite(db_config: dict[str, Any]) -> sqlite3.Connection:
    path = db_config.get("path") or db_config.get("database")
    if not path:
        raise ValueError("sqlite config requires database.path")
    uri = f"file:{Path(path).as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def get_sqlalchemy(config: dict[str, Any]) -> tuple[Any, Any, str]:
    try:
        from sqlalchemy import create_engine, text  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("Non-sqlite databases require SQLAlchemy and the matching database driver") from exc

    db_config = normalize_db_config(config["database"])
    url = db_config.get("url")
    if not url:
        raise ValueError("Non-sqlite config requires database.url")

    db_type = str(db_config.get("type", "")).lower()
    return create_engine(url, isolation_level="AUTOCOMMIT"), text, db_type


def fetch_sqlite(config: dict[str, Any], sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    max_rows = int(config.get("query", {}).get("max_rows", 100))
    conn = connect_sqlite(config["database"])
    try:
        conn.execute("PRAGMA query_only = ON")
        cursor = conn.execute(f"SELECT * FROM ({sql}) AS readonly_query LIMIT :__limit", {**params, "__limit": max_rows})
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def fetch_with_sqlalchemy(config: dict[str, Any], sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    max_rows = int(config.get("query", {}).get("max_rows", 100))
    engine, text, db_type = get_sqlalchemy(config)
    limited_sql = f"SELECT * FROM ({sql}) AS readonly_query LIMIT :__limit"
    with engine.connect() as conn:
        if db_type in {"postgres", "postgresql"}:
            conn.execute(text("BEGIN READ ONLY"))
        elif db_type in {"mysql", "mariadb"}:
            conn.execute(text("START TRANSACTION READ ONLY"))
        try:
            rows = conn.execute(text(limited_sql), {**params, "__limit": max_rows}).mappings().all()
            return [dict(row) for row in rows]
        finally:
            if db_type in {"postgres", "postgresql", "mysql", "mariadb"}:
                conn.execute(text("ROLLBACK"))


def fetch_rows(config: dict[str, Any], sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    db_config = config.get("database")
    if not isinstance(db_config, dict):
        raise ValueError("config.yml requires a database section")

    db_config = normalize_db_config(db_config)
    db_type = str(db_config.get("type", "sqlite")).lower()
    config = {**config, "database": db_config}
    if db_type == "sqlite":
        return fetch_sqlite(config, sql, params)
    return fetch_with_sqlalchemy(config, sql, params)


def load_query_schema(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    sql = f"""
SELECT
  table_name,
  field_name,
  field_type,
  role_rule,
  table_name_comment,
  field_name_comment
FROM {CONFIG_TABLE_NAME}
WHERE rec_flag = 1
ORDER BY table_name, id
"""
    rows = fetch_rows(config, sql, {})
    schema: dict[str, dict[str, Any]] = {}
    for row in rows:
        table_name = str(row["table_name"])
        field_name = str(row["field_name"])
        validate_identifier(table_name)
        validate_identifier(field_name)
        table = schema.setdefault(
            table_name,
            {
                "table_name": table_name,
                "table_name_comment": row.get("table_name_comment"),
                "fields": {},
            },
        )
        table["fields"][field_name] = {
            "field_name": field_name,
            "field_type": row.get("field_type"),
            "role_rule": row.get("role_rule"),
            "field_name_comment": row.get("field_name_comment"),
        }
    return schema


def allowed_fields_for_table(schema: dict[str, dict[str, Any]], table: str) -> set[str]:
    if table == CONFIG_TABLE_NAME:
        return CONFIG_TABLE_FIELDS
    if table not in schema:
        raise ValueError(f"Table is not configured for query access: {table}")
    return set(schema[table]["fields"].keys())


def validate_generated_sql(sql: str, schema: dict[str, dict[str, Any]]) -> str:
    normalized = validate_read_only_sql(sql)
    table_matches = re.findall(r"\b(?:FROM|JOIN)\s+`?([A-Za-z_][A-Za-z0-9_]*)`?", normalized, flags=re.IGNORECASE)
    if not table_matches:
        raise ValueError("SQL must include at least one configured table")

    allowed_fields: set[str] = set()
    for table in table_matches:
        validate_identifier(table)
        allowed_fields.update(allowed_fields_for_table(schema, table))

    for forbidden_table in re.findall(r"\b(?:FROM|JOIN)\s+`?([A-Za-z_][A-Za-z0-9_]*)`?", normalized, flags=re.IGNORECASE):
        if forbidden_table != CONFIG_TABLE_NAME and forbidden_table not in schema:
            raise ValueError(f"Table is not configured for query access: {forbidden_table}")

    selected_part = re.search(r"\bSELECT\b(.*?)\bFROM\b", normalized, flags=re.IGNORECASE | re.DOTALL)
    if selected_part and selected_part.group(1).strip() == "*":
        raise ValueError("SELECT * is not allowed; choose configured fields explicitly")

    referenced = re.findall(r"(?:^|[^.\w])`?([A-Za-z_][A-Za-z0-9_]*)`?(?=\s*(?:=|<>|!=|>|<|>=|<=|,|\)|\bAS\b|\bLIKE\b|\bIN\b|\bIS\b))", normalized, flags=re.IGNORECASE)
    sql_keywords = {
        "SELECT", "FROM", "WHERE", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "ON", "AND", "OR", "AS", "COUNT",
        "SUM", "AVG", "MIN", "MAX", "DATE", "CAST", "GROUP", "BY", "ORDER", "HAVING", "LIMIT", "DESC", "ASC",
        "LIKE", "IN", "IS", "NULL", "NOT", "DISTINCT", "WITH",
    }
    for name in referenced:
        upper = name.upper()
        if upper in sql_keywords or name in table_matches or name == "readonly_query":
            continue
        if name not in allowed_fields and name not in CONFIG_TABLE_FIELDS:
            raise ValueError(f"Field is not configured for query access: {name}")
    return normalized


def build_select_sql(schema: dict[str, dict[str, Any]], table: str, fields: list[str], where: list[str], order_by: str | None) -> str:
    table = validate_identifier(table)
    allowed_fields = allowed_fields_for_table(schema, table)
    if not fields:
        fields = list(allowed_fields)

    for field in fields:
        validate_identifier(field)
        if field not in allowed_fields:
            raise ValueError(f"Field is not configured for query access: {field}")

    clauses = [f"SELECT {', '.join(fields)}", f"FROM {table}"]
    if where:
        for field in where:
            validate_identifier(field)
            if field not in allowed_fields:
                raise ValueError(f"Filter field is not configured for query access: {field}")
        clauses.append("WHERE " + " AND ".join(f"{field} = :{field}" for field in where))
    if order_by:
        order_by = validate_identifier(order_by)
        if order_by not in allowed_fields:
            raise ValueError(f"Order field is not configured for query access: {order_by}")
        clauses.append(f"ORDER BY {order_by}")
    return "\n".join(clauses)


def write_output(rows: Any, output: str) -> None:
    if output == "json":
        print(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
        return

    if output == "csv":
        if not rows:
            return
        writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
        return

    raise ValueError("output must be json or csv")


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute and generate read-only SQL from config.yml database settings.")
    parser.add_argument("--config", default="config.yml", help="Path to config.yml")
    parser.add_argument("--sql", help="Read-only SQL string. Use --sql-file for longer queries.")
    parser.add_argument("--sql-file", help="File containing a read-only SQL query")
    parser.add_argument("--params", help="JSON object of SQL parameters, e.g. '{\"name\": \"张三\"}'")
    parser.add_argument("--output", choices=["json", "csv"], default="json")
    parser.add_argument("--show-schema", action="store_true", help=f"Print queryable tables and fields from {CONFIG_TABLE_NAME}")
    parser.add_argument("--generate-select", action="store_true", help="Generate a SELECT using configured tables and fields")
    parser.add_argument("--table", help="Configured table name for --generate-select")
    parser.add_argument("--fields", help="Comma-separated configured field names for --generate-select")
    parser.add_argument("--where", help="Comma-separated configured field names to parameterize in WHERE")
    parser.add_argument("--order-by", help="Configured field name for ORDER BY")
    parser.add_argument("--execute", action="store_true", help="Execute generated SQL after validation")
    parser.add_argument("--allow-raw-sql", action="store_true", help="Allow --sql/--sql-file execution for trusted admin-generated SQL only")
    args = parser.parse_args()

    try:
        config = load_config(Path(args.config))

        if args.show_schema:
            write_output(load_query_schema(config), args.output)
            return 0

        if args.generate_select:
            if not args.table:
                raise ValueError("--generate-select requires --table")
            schema = load_query_schema(config)
            sql = build_select_sql(schema, args.table, split_csv(args.fields), split_csv(args.where), args.order_by)
            if not args.execute:
                print(sql)
                return 0
            params = load_params(args.params)
            rows = fetch_rows(config, validate_generated_sql(sql, schema), params)
            write_output(rows, args.output)
            logger.log_sql(sql, params=params, row_count=len(rows))
            return 0

        if bool(args.sql) == bool(args.sql_file):
            raise ValueError("Provide exactly one of --sql, --sql-file, --show-schema, or --generate-select")
        if not args.allow_raw_sql:
            raise ValueError("Direct SQL execution is disabled by default; use --generate-select for user requests")

        sql_input = args.sql if args.sql else Path(args.sql_file).read_text(encoding="utf-8")
        sql = validate_read_only_sql(sql_input)
        schema = load_query_schema(config)
        sql = validate_generated_sql(sql, schema)
        params = load_params(args.params)
        rows = fetch_rows(config, sql, params)
        write_output(rows, args.output)
        logger.log_sql(sql_input, params=params, row_count=len(rows))
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        logger.log_sql("", error=str(exc), success=False)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
