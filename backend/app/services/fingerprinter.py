from dataclasses import dataclass, field
import hashlib
import re
from typing import List, Set
import sqlglot
from sqlglot import exp


PG_PARAM_RE = re.compile(r"\$\d+")
WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class FingerprintResult:
    fingerprint_hash: str
    normalized_sql: str
    query_type: str
    tables_referenced: List[str] = field(default_factory=list)
    where_columns: List[str] = field(default_factory=list)
    join_columns: List[str] = field(default_factory=list)
    order_by_columns: List[str] = field(default_factory=list)
    join_count: int = 0
    has_offset: bool = False
    has_leading_wildcard_like: bool = False
    has_select_star: bool = False
    parse_succeeded: bool = True


class QueryFingerprinter:
    """
    Normalizes PostgreSQL SQL statements via SQLGlot AST transformation.
    - Groups equivalent parameterized queries (e.g. `WHERE id = 1` and `WHERE id = 42`).
    - Collapses homogeneous `IN (1, 2, 3)` literal lists to `IN (?)`.
    - Preserves structural differences (tables, columns, JOIN types, ORDER BY, GROUP BY, LIMIT/OFFSET, IS NULL).
    """

    def fingerprint(self, sql: str) -> FingerprintResult:
        raw = (sql or "").strip()
        if not raw:
            digest = hashlib.sha256(b"").hexdigest()
            return FingerprintResult(
                fingerprint_hash=digest,
                normalized_sql="",
                query_type="OTHER",
                parse_succeeded=False,
            )

        # Replace PostgreSQL $1, $2 parameters with ? before parsing so AST stays uniform
        prepped = PG_PARAM_RE.sub("?", raw)

        try:
            parsed = sqlglot.parse_one(prepped, read="postgres")
        except Exception:
            return self._fallback_fingerprint(prepped)

        query_type = self._extract_query_type(parsed)
        tables = self._extract_tables(parsed)
        where_cols = self._extract_where_columns(parsed)
        join_cols = self._extract_join_columns(parsed)
        order_cols = self._extract_order_by_columns(parsed)
        join_count = len(list(parsed.find_all(exp.Join)))
        has_offset = parsed.find(exp.Offset) is not None
        has_leading_wildcard = self._detect_leading_wildcard_like(parsed)
        has_select_star = any(isinstance(s, exp.Star) for s in parsed.find_all(exp.Star))

        # Clone & normalize AST literals while preserving structure
        normalized_ast = parsed.copy()
        normalized_ast = normalized_ast.transform(self._normalize_node)
        normalized_sql = WHITESPACE_RE.sub(" ", normalized_ast.sql(dialect="postgres")).strip()
        digest = hashlib.sha256(normalized_sql.encode("utf-8")).hexdigest()

        return FingerprintResult(
            fingerprint_hash=digest,
            normalized_sql=normalized_sql,
            query_type=query_type,
            tables_referenced=tables,
            where_columns=where_cols,
            join_columns=join_cols,
            order_by_columns=order_cols,
            join_count=join_count,
            has_offset=has_offset,
            has_leading_wildcard_like=has_leading_wildcard,
            has_select_star=has_select_star,
            parse_succeeded=True,
        )

    @staticmethod
    def _normalize_node(node: exp.Expression) -> exp.Expression:
        # Collapse IN (lit1, lit2, ...) -> IN (?)
        if isinstance(node, exp.In) and node.expressions:
            all_const = all(
                isinstance(e, (exp.Literal, exp.Placeholder, exp.Neg)) for e in node.expressions
            )
            if all_const:
                node.set("expressions", [exp.Placeholder()])
                return node

        # Replace string/number literals with ?
        if isinstance(node, exp.Literal):
            return exp.Placeholder()

        # Replace negative numeric literals (-5) with ?
        if isinstance(node, exp.Neg) and isinstance(node.this, (exp.Literal, exp.Placeholder)):
            return exp.Placeholder()

        return node

    @staticmethod
    def _extract_query_type(node: exp.Expression) -> str:
        if isinstance(node, exp.Select) or isinstance(node, exp.Union):
            return "SELECT"
        if isinstance(node, exp.Insert):
            return "INSERT"
        if isinstance(node, exp.Update):
            return "UPDATE"
        if isinstance(node, exp.Delete):
            return "DELETE"
        return node.key.upper() if getattr(node, "key", None) else "OTHER"

    @staticmethod
    def _extract_tables(node: exp.Expression) -> List[str]:
        seen: Set[str] = set()
        result: List[str] = []
        for tbl in node.find_all(exp.Table):
            if tbl.name:
                full = f"{tbl.db}.{tbl.name}" if tbl.db else tbl.name
                low = full.lower()
                if low not in seen:
                    seen.add(low)
                    result.append(low)
        return result

    @staticmethod
    def _extract_where_columns(node: exp.Expression) -> List[str]:
        cols: List[str] = []
        seen: Set[str] = set()
        for where in node.find_all(exp.Where):
            for col in where.find_all(exp.Column):
                name = col.name.lower() if col.name else ""
                if name and name not in seen:
                    seen.add(name)
                    cols.append(name)
        return cols

    @staticmethod
    def _extract_join_columns(node: exp.Expression) -> List[str]:
        cols: List[str] = []
        seen: Set[str] = set()
        for join in node.find_all(exp.Join):
            on_clause = join.args.get("on")
            if on_clause:
                for col in on_clause.find_all(exp.Column):
                    name = col.name.lower() if col.name else ""
                    if name and name not in seen:
                        seen.add(name)
                        cols.append(name)
        return cols

    @staticmethod
    def _extract_order_by_columns(node: exp.Expression) -> List[str]:
        cols: List[str] = []
        seen: Set[str] = set()
        for order in node.find_all(exp.Order):
            for col in order.find_all(exp.Column):
                name = col.name.lower() if col.name else ""
                if name and name not in seen:
                    seen.add(name)
                    cols.append(name)
        return cols

    @staticmethod
    def _detect_leading_wildcard_like(node: exp.Expression) -> bool:
        for like_node in list(node.find_all(exp.Like)) + list(node.find_all(exp.ILike)):
            pattern = like_node.expression
            if isinstance(pattern, exp.Literal) and pattern.is_string:
                if str(pattern.this).startswith("%"):
                    return True
        return False

    @staticmethod
    def _fallback_fingerprint(sql: str) -> FingerprintResult:
        # Fallback regex normalization if SQLGlot cannot parse a dialect-specific statement
        norm = re.sub(r"'[^']*'", "?", sql)
        norm = re.sub(r"\b\d+(\.\d+)?\b", "?", norm)
        norm = WHITESPACE_RE.sub(" ", norm).strip()
        first_word = norm.split(" ", 1)[0].upper() if norm else "OTHER"
        q_type = first_word if first_word in {"SELECT", "INSERT", "UPDATE", "DELETE"} else "OTHER"
        digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        return FingerprintResult(
            fingerprint_hash=digest,
            normalized_sql=norm,
            query_type=q_type,
            parse_succeeded=False,
        )
