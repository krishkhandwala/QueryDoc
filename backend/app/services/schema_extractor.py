from typing import Any, Dict, List
import psycopg2.extras
from app.core.logging import get_logger
from app.db.models import DatabaseConnection
from app.services.connection_manager import ConnectionManager

logger = get_logger(__name__)


class SchemaExtractor:
    """Extracts structured PostgreSQL schema metadata, constraints, indexes, and table statistics."""

    def __init__(self, conn_manager: ConnectionManager | None = None) -> None:
        self.conn_manager = conn_manager or ConnectionManager()

    def extract(self, conn_model: DatabaseConnection) -> Dict[str, Any]:
        with self.conn_manager.open_readonly_connection(conn_model) as pg_conn:
            with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                tables = self._fetch_tables(cur)
                columns = self._fetch_columns(cur)
                constraints = self._fetch_constraints(cur)
                indexes = self._fetch_indexes(cur)

        return self.assemble_schema(tables, columns, constraints, indexes)

    @staticmethod
    def _fetch_tables(cur) -> List[Dict[str, Any]]:
        cur.execute(
            """
            SELECT
                n.nspname AS schema_name,
                c.relname AS table_name,
                GREATEST(c.reltuples::bigint, 0) AS approx_row_count,
                pg_total_relation_size(c.oid) AS total_bytes,
                pg_relation_size(c.oid) AS table_bytes,
                pg_indexes_size(c.oid) AS index_bytes,
                COALESCE(s.seq_scan, 0) AS seq_scan,
                COALESCE(s.seq_tup_read, 0) AS seq_tup_read,
                COALESCE(s.idx_scan, 0) AS idx_scan,
                COALESCE(s.idx_tup_fetch, 0) AS idx_tup_fetch,
                COALESCE(s.n_live_tup, 0) AS n_live_tup,
                COALESCE(s.n_dead_tup, 0) AS n_dead_tup
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_catalog.pg_stat_user_tables s
                ON s.schemaname = n.nspname AND s.relname = c.relname
            WHERE c.relkind IN ('r', 'p')
              AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            ORDER BY n.nspname, c.relname
            """
        )
        return [dict(r) for r in cur.fetchall()]

    @staticmethod
    def _fetch_columns(cur) -> List[Dict[str, Any]]:
        cur.execute(
            """
            SELECT
                table_schema AS schema_name,
                table_name,
                column_name,
                ordinal_position,
                data_type,
                udt_name,
                (is_nullable = 'YES') AS is_nullable,
                column_default
            FROM information_schema.columns
            WHERE table_schema NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            ORDER BY table_schema, table_name, ordinal_position
            """
        )
        return [dict(r) for r in cur.fetchall()]

    @staticmethod
    def _fetch_constraints(cur) -> List[Dict[str, Any]]:
        cur.execute(
            """
            SELECT
                n.nspname AS schema_name,
                c.relname AS table_name,
                con.conname AS constraint_name,
                CASE con.contype
                    WHEN 'p' THEN 'PRIMARY KEY'
                    WHEN 'f' THEN 'FOREIGN KEY'
                    WHEN 'u' THEN 'UNIQUE'
                    WHEN 'c' THEN 'CHECK'
                    ELSE con.contype::text
                END AS constraint_type,
                pg_get_constraintdef(con.oid) AS definition,
                ARRAY(
                    SELECT a.attname
                    FROM unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord)
                    JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
                    ORDER BY k.ord
                ) AS columns,
                fn.nspname AS ref_schema,
                fc.relname AS ref_table,
                ARRAY(
                    SELECT a.attname
                    FROM unnest(con.confkey) WITH ORDINALITY AS k(attnum, ord)
                    JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.attnum
                    ORDER BY k.ord
                ) AS ref_columns
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_class fc ON fc.oid = con.confrelid
            LEFT JOIN pg_namespace fn ON fn.oid = fc.relnamespace
            WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            ORDER BY n.nspname, c.relname, con.conname
            """
        )
        return [dict(r) for r in cur.fetchall()]

    @staticmethod
    def _fetch_indexes(cur) -> List[Dict[str, Any]]:
        cur.execute(
            """
            SELECT
                ns.nspname AS schema_name,
                t.relname AS table_name,
                i.relname AS index_name,
                ix.indisunique AS is_unique,
                ix.indisprimary AS is_primary,
                am.amname AS access_method,
                pg_get_indexdef(i.oid) AS definition,
                pg_relation_size(i.oid) AS index_bytes,
                COALESCE(s.idx_scan, 0) AS idx_scan,
                ARRAY(
                    SELECT a.attname
                    FROM unnest(ix.indkey) WITH ORDINALITY AS k(attnum, ord)
                    LEFT JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
                    WHERE k.attnum > 0
                    ORDER BY k.ord
                ) AS columns
            FROM pg_index ix
            JOIN pg_class t ON t.oid = ix.indrelid
            JOIN pg_class i ON i.oid = ix.indexrelid
            JOIN pg_namespace ns ON ns.oid = t.relnamespace
            JOIN pg_am am ON am.oid = i.relam
            LEFT JOIN pg_stat_user_indexes s ON s.indexrelid = i.oid
            WHERE ns.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            ORDER BY ns.nspname, t.relname, i.relname
            """
        )
        return [dict(r) for r in cur.fetchall()]

    @staticmethod
    def assemble_schema(
        tables: List[Dict[str, Any]],
        columns: List[Dict[str, Any]],
        constraints: List[Dict[str, Any]],
        indexes: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Builds a clean hierarchical internal representation of the PostgreSQL schema."""
        schemas_map: Dict[str, Dict[str, Any]] = {}
        table_lookup: Dict[tuple[str, str], Dict[str, Any]] = {}

        for t in tables:
            s_name = t["schema_name"]
            t_name = t["table_name"]
            if s_name not in schemas_map:
                schemas_map[s_name] = {"name": s_name, "tables": []}

            table_obj: Dict[str, Any] = {
                "schema": s_name,
                "name": t_name,
                "approx_row_count": int(t.get("approx_row_count", 0)),
                "total_bytes": int(t.get("total_bytes", 0)),
                "table_bytes": int(t.get("table_bytes", 0)),
                "index_bytes": int(t.get("index_bytes", 0)),
                "seq_scan": int(t.get("seq_scan", 0)),
                "seq_tup_read": int(t.get("seq_tup_read", 0)),
                "idx_scan": int(t.get("idx_scan", 0)),
                "idx_tup_fetch": int(t.get("idx_tup_fetch", 0)),
                "n_live_tup": int(t.get("n_live_tup", 0)),
                "n_dead_tup": int(t.get("n_dead_tup", 0)),
                "columns": [],
                "primary_key": [],
                "foreign_keys": [],
                "constraints": [],
                "indexes": [],
            }
            schemas_map[s_name]["tables"].append(table_obj)
            table_lookup[(s_name, t_name)] = table_obj

        for col in columns:
            key = (col["schema_name"], col["table_name"])
            if key in table_lookup:
                table_lookup[key]["columns"].append(
                    {
                        "name": col["column_name"],
                        "data_type": col["data_type"],
                        "udt_name": col["udt_name"],
                        "is_nullable": bool(col["is_nullable"]),
                        "default": col.get("column_default"),
                        "position": int(col.get("ordinal_position", 0)),
                    }
                )

        for con in constraints:
            key = (con["schema_name"], con["table_name"])
            if key not in table_lookup:
                continue
            con_entry = {
                "name": con["constraint_name"],
                "type": con["constraint_type"],
                "columns": list(con.get("columns") or []),
                "definition": con.get("definition"),
            }
            table_lookup[key]["constraints"].append(con_entry)
            if con["constraint_type"] == "PRIMARY KEY":
                table_lookup[key]["primary_key"] = list(con.get("columns") or [])
            elif con["constraint_type"] == "FOREIGN KEY":
                table_lookup[key]["foreign_keys"].append(
                    {
                        "name": con["constraint_name"],
                        "columns": list(con.get("columns") or []),
                        "ref_schema": con.get("ref_schema"),
                        "ref_table": con.get("ref_table"),
                        "ref_columns": list(con.get("ref_columns") or []),
                    }
                )

        total_indexes = 0
        for idx in indexes:
            key = (idx["schema_name"], idx["table_name"])
            if key not in table_lookup:
                continue
            total_indexes += 1
            table_lookup[key]["indexes"].append(
                {
                    "name": idx["index_name"],
                    "columns": list(idx.get("columns") or []),
                    "is_unique": bool(idx.get("is_unique", False)),
                    "is_primary": bool(idx.get("is_primary", False)),
                    "access_method": idx.get("access_method", "btree"),
                    "definition": idx.get("definition", ""),
                    "index_bytes": int(idx.get("index_bytes", 0)),
                    "idx_scan": int(idx.get("idx_scan", 0)),
                }
            )

        return {
            "schemas": list(schemas_map.values()),
            "summary": {
                "schema_count": len(schemas_map),
                "table_count": len(table_lookup),
                "index_count": total_indexes,
            },
        }
