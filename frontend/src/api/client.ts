const API_BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000") + "/api/v1";

export interface Connection {
  id: string;
  name: string;
  host: string;
  port: number;
  database: string;
  username: string;
  ssl_mode: string;
  is_read_only: boolean;
  connect_timeout_sec: number;
  statement_timeout_ms: number;
  pg_version?: string | null;
  pg_stat_statements_available: boolean;
  status: string;
  last_error?: string | null;
  last_tested_at?: string | null;
  created_at: string;
}

export interface ConnectionCreatePayload {
  name: string;
  host: string;
  port: number;
  database: string;
  username: string;
  password: string;
  ssl_mode: string;
  connect_timeout_sec: number;
  statement_timeout_ms: number;
}

export interface QueryStatItem {
  id: string;
  captured_at: string;
  measurement_type: string;
  calls: number;
  total_exec_time_ms: number;
  mean_exec_time_ms: number;
  min_exec_time_ms?: number | null;
  max_exec_time_ms?: number | null;
  rows: number;
  shared_blks_hit: number;
  shared_blks_read: number;
  temp_blks_written: number;
  delta_calls?: number | null;
  delta_total_exec_time_ms?: number | null;
  delta_rows?: number | null;
  window_seconds?: number | null;
}

export interface QueryExplorerItem {
  id: string;
  fingerprint_hash: string;
  normalized_sql: string;
  sample_sql: string;
  query_type: string;
  tables_referenced: string[];
  first_seen_at: string;
  last_seen_at: string;
  latest_stats?: QueryStatItem | null;
  findings_count: number;
}

export interface DiagnosticFinding {
  id: string;
  connection_id: string;
  fingerprint_id?: string | null;
  rule_code: string;
  severity: "critical" | "high" | "medium" | "low" | "info";
  category: string;
  title: string;
  summary: string;
  evidence: Record<string, unknown>;
  recommendation: string;
  detected_at: string;
}

export interface QueryDetail {
  query: QueryExplorerItem;
  history: QueryStatItem[];
  findings: DiagnosticFinding[];
}

export interface SchemaSnapshot {
  id: string;
  connection_id: string;
  captured_at: string;
  schema_count: number;
  table_count: number;
  index_count: number;
  schema_payload: {
    schemas: Array<{
      name: string;
      tables: Array<{
        schema: string;
        name: string;
        approx_row_count: number;
        total_bytes: number;
        table_bytes: number;
        index_bytes: number;
        seq_scan: number;
        idx_scan: number;
        columns: Array<{
          name: string;
          data_type: string;
          is_nullable: boolean;
        }>;
        primary_key: string[];
        foreign_keys: Array<{
          name: string;
          columns: string[];
          ref_table: string;
          ref_columns: string[];
        }>;
        indexes: Array<{
          name: string;
          columns: string[];
          is_unique: boolean;
          is_primary: boolean;
          access_method: string;
          definition: string;
        }>;
      }>;
    }>;
  };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const api = {
  listConnections: () => request<Connection[]>("/connections"),
  createConnection: (payload: ConnectionCreatePayload) =>
    request<Connection>("/connections", { method: "POST", body: JSON.stringify(payload) }),
  deleteConnection: (id: string) =>
    request<void>(`/connections/${id}`, { method: "DELETE" }),
  testConnection: (id: string) =>
    request<{ success: boolean; pg_version?: string; pg_stat_statements_available: boolean; error?: string }>(
      `/connections/${id}/test`,
      { method: "POST" }
    ),
  extractSchema: (id: string) =>
    request<SchemaSnapshot>(`/connections/${id}/schema/extract`, { method: "POST" }),
  getSchema: (id: string) => request<SchemaSnapshot>(`/connections/${id}/schema`),
  collectWorkload: (id: string) =>
    request<{ queries_observed: number; fingerprints_upserted: number; snapshots_created: number }>(
      `/connections/${id}/workload/collect`,
      { method: "POST" }
    ),
  listQueries: (
    id: string,
    params: { search?: string; min_mean_ms?: string; sort_by?: string; query_type?: string }
  ) => {
    const q = new URLSearchParams();
    if (params.search) q.set("search", params.search);
    if (params.min_mean_ms) q.set("min_mean_ms", params.min_mean_ms);
    if (params.sort_by) q.set("sort_by", params.sort_by);
    if (params.query_type) q.set("query_type", params.query_type);
    return request<QueryExplorerItem[]>(`/connections/${id}/queries?${q.toString()}`);
  },
  getQueryDetail: (connectionId: string, fingerprintId: string) =>
    request<QueryDetail>(`/connections/${connectionId}/queries/${fingerprintId}`),
  runDiagnostics: (id: string) =>
    request<DiagnosticFinding[]>(`/connections/${id}/diagnostics/run`, { method: "POST" }),
  listDiagnostics: (id: string) => request<DiagnosticFinding[]>(`/connections/${id}/diagnostics`),
};
