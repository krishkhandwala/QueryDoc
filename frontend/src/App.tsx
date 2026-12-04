import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Database,
  Layers,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  api,
  Connection,
  DiagnosticFinding,
  QueryDetail,
  QueryExplorerItem,
  SchemaSnapshot,
} from "./api/client";

type Tab = "queries" | "schema" | "diagnostics";

const SEVERITY_COLORS: Record<string, string> = {
  critical: "bg-red-500/20 text-red-300 border-red-500/40",
  high: "bg-orange-500/20 text-orange-300 border-orange-500/40",
  medium: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  low: "bg-sky-500/20 text-sky-300 border-sky-500/40",
  info: "bg-slate-500/20 text-slate-300 border-slate-500/40",
};

export default function App() {
  const [connections, setConnections] = useState<Connection[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<Tab>("queries");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Query Explorer state
  const [queries, setQueries] = useState<QueryExplorerItem[]>([]);
  const [search, setSearch] = useState("");
  const [minMeanMs, setMinMeanMs] = useState("");
  const [sortBy, setSortBy] = useState("total_exec_time_ms");
  const [selectedQuery, setSelectedQuery] = useState<QueryDetail | null>(null);

  // Schema & Diagnostics state
  const [schema, setSchema] = useState<SchemaSnapshot | null>(null);
  const [findings, setFindings] = useState<DiagnosticFinding[]>([]);

  // New Connection modal
  const [showNewConn, setShowNewConn] = useState(false);
  const [connForm, setConnForm] = useState({
    name: "Benchmark E-Commerce PG",
    host: "localhost",
    port: 5434,
    database: "ecommerce_bench",
    username: "qd_monitor",
    password: "qd_monitor_pass",
    ssl_mode: "prefer",
    connect_timeout_sec: 5,
    statement_timeout_ms: 5000,
  });

  const selectedConn = connections.find((c) => c.id === selectedId) || null;

  const loadConnections = async () => {
    try {
      const list = await api.listConnections();
      setConnections(list);
      if (!selectedId && list.length > 0) setSelectedId(list[0].id);
    } catch (e) {
      setErrorMsg(String(e));
    }
  };

  const loadActiveData = async (connId: string) => {
    try {
      const [qList, dList] = await Promise.all([
        api.listQueries(connId, { search, min_mean_ms: minMeanMs, sort_by: sortBy }),
        api.listDiagnostics(connId),
      ]);
      setQueries(qList);
      setFindings(dList);
      api
        .getSchema(connId)
        .then(setSchema)
        .catch(() => setSchema(null));
    } catch (e) {
      setErrorMsg(String(e));
    }
  };

  useEffect(() => {
    loadConnections();
  }, []);

  useEffect(() => {
    if (selectedId) loadActiveData(selectedId);
  }, [selectedId, search, minMeanMs, sortBy]);

  const runAction = async (label: string, fn: () => Promise<void>) => {
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(label);
    try {
      await fn();
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      setStatusMsg(null);
    }
  };

  const handleCreateConnection = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction("Creating connection...", async () => {
      const created = await api.createConnection(connForm);
      setShowNewConn(false);
      await loadConnections();
      setSelectedId(created.id);
    });
  };

  return (
    <div className="min-h-screen flex bg-slate-950 text-slate-100">
      {/* Sidebar: Connections */}
      <aside className="w-72 border-r border-slate-800 bg-slate-900/60 flex flex-col">
        <div className="p-5 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center text-emerald-400">
              <Activity size={18} />
            </div>
            <div>
              <h1 className="font-semibold text-sm tracking-tight">QueryDoctor</h1>
              <p className="text-[11px] text-slate-400">DB Intelligence · Phase 1</p>
            </div>
          </div>
          <button
            onClick={() => setShowNewConn(true)}
            className="p-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white"
            title="Add PostgreSQL Connection"
          >
            <Plus size={16} />
          </button>
        </div>

        <div className="p-3 flex-1 overflow-y-auto space-y-2">
          <div className="text-[11px] uppercase tracking-wider text-slate-500 px-2 font-medium">
            PostgreSQL Instances
          </div>
          {connections.length === 0 ? (
            <div className="text-xs text-slate-500 px-2 py-6 text-center border border-dashed border-slate-800 rounded-xl">
              No databases connected yet. Click + to add a read-only PostgreSQL instance.
            </div>
          ) : (
            connections.map((c) => (
              <div
                key={c.id}
                onClick={() => setSelectedId(c.id)}
                className={`p-3 rounded-xl border cursor-pointer transition-all ${
                  selectedId === c.id
                    ? "bg-slate-800 border-emerald-500/50"
                    : "bg-slate-900/50 border-slate-800 hover:border-slate-700"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <Database size={14} className="text-emerald-400 shrink-0" />
                    <span className="text-xs font-medium truncate">{c.name}</span>
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      runAction("Deleting connection...", async () => {
                        await api.deleteConnection(c.id);
                        if (selectedId === c.id) setSelectedId(null);
                        await loadConnections();
                      });
                    }}
                    className="text-slate-500 hover:text-red-400"
                    title="Delete connection"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
                <div className="text-[11px] text-slate-400 mt-1 truncate">
                  {c.host}:{c.port}/{c.database}
                </div>
                <div className="flex items-center gap-2 mt-2 text-[10px]">
                  <span
                    className={`px-2 py-0.5 rounded-full border ${
                      c.status === "connected"
                        ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                        : c.status === "error"
                        ? "bg-red-500/15 text-red-300 border-red-500/30"
                        : "bg-slate-800 text-slate-400 border-slate-700"
                    }`}
                  >
                    {c.status}
                  </span>
                  <span className="text-slate-500 flex items-center gap-1">
                    <ShieldCheck size={11} className="text-emerald-400" /> RO
                  </span>
                </div>
              </div>
            ))
          )}
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 flex flex-col min-w-0">
        {selectedConn ? (
          <>
            {/* Top Action Bar */}
            <header className="px-6 py-4 border-b border-slate-800 bg-slate-900/40 flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold flex items-center gap-2">
                  {selectedConn.name}
                  {selectedConn.pg_stat_statements_available && (
                    <span className="text-[11px] font-normal px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                      pg_stat_statements active
                    </span>
                  )}
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  {selectedConn.pg_version || `${selectedConn.host}:${selectedConn.port}/${selectedConn.database}`}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  disabled={busy}
                  onClick={() =>
                    runAction("Testing connectivity...", async () => {
                      await api.testConnection(selectedConn.id);
                      await loadConnections();
                    })
                  }
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs flex items-center gap-1.5"
                >
                  <RefreshCw size={13} /> Test
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    runAction("Extracting schema...", async () => {
                      const s = await api.extractSchema(selectedConn.id);
                      setSchema(s);
                    })
                  }
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs flex items-center gap-1.5"
                >
                  <Layers size={13} /> Extract Schema
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    runAction("Collecting pg_stat_statements...", async () => {
                      await api.collectWorkload(selectedConn.id);
                      await loadActiveData(selectedConn.id);
                    })
                  }
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium flex items-center gap-1.5"
                >
                  <Play size={13} /> Collect Workload
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    runAction("Running diagnostic rules...", async () => {
                      const f = await api.runDiagnostics(selectedConn.id);
                      setFindings(f);
                      await loadActiveData(selectedConn.id);
                    })
                  }
                  className="px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white text-xs font-medium flex items-center gap-1.5"
                >
                  <AlertTriangle size={13} /> Run Diagnostics
                </button>
              </div>
            </header>

            {/* Alerts */}
            {(statusMsg || errorMsg) && (
              <div className="px-6 pt-3">
                {statusMsg && (
                  <div className="text-xs px-3 py-2 rounded-lg bg-sky-500/15 border border-sky-500/30 text-sky-300">
                    {statusMsg}
                  </div>
                )}
                {errorMsg && (
                  <div className="text-xs px-3 py-2 rounded-lg bg-red-500/15 border border-red-500/30 text-red-300 flex justify-between">
                    <span>{errorMsg}</span>
                    <button onClick={() => setErrorMsg(null)}>
                      <X size={14} />
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Tabs */}
            <div className="px-6 pt-4 border-b border-slate-800 flex gap-6 text-xs font-medium">
              <button
                onClick={() => setActiveTab("queries")}
                className={`pb-3 border-b-2 flex items-center gap-1.5 ${
                  activeTab === "queries"
                    ? "border-emerald-400 text-emerald-300"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                <Terminal size={14} /> Query Explorer ({queries.length})
              </button>
              <button
                onClick={() => setActiveTab("schema")}
                className={`pb-3 border-b-2 flex items-center gap-1.5 ${
                  activeTab === "schema"
                    ? "border-emerald-400 text-emerald-300"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                <Layers size={14} /> Schema Intelligence ({schema?.table_count ?? 0} tables)
              </button>
              <button
                onClick={() => setActiveTab("diagnostics")}
                className={`pb-3 border-b-2 flex items-center gap-1.5 ${
                  activeTab === "diagnostics"
                    ? "border-emerald-400 text-emerald-300"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                <AlertTriangle size={14} /> Diagnostics ({findings.length})
              </button>
            </div>

            {/* Tab Content */}
            <div className="p-6 flex-1 overflow-y-auto">
              {activeTab === "queries" && (
                <div className="space-y-4">
                  {/* Filters */}
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="relative flex-1 min-w-[220px]">
                      <Search size={14} className="absolute left-3 top-2.5 text-slate-500" />
                      <input
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Search normalized SQL..."
                        className="w-full pl-9 pr-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-xs focus:outline-none focus:border-emerald-500"
                      />
                    </div>
                    <input
                      type="number"
                      min="0"
                      step="1"
                      value={minMeanMs}
                      onChange={(e) => setMinMeanMs(e.target.value)}
                      placeholder="Min mean (ms)"
                      className="w-36 px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-xs"
                    />
                    <select
                      value={sortBy}
                      onChange={(e) => setSortBy(e.target.value)}
                      className="px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-xs"
                    >
                      <option value="total_exec_time_ms">Sort: Total Exec Time</option>
                      <option value="mean_exec_time_ms">Sort: Mean Exec Time</option>
                      <option value="calls">Sort: Calls</option>
                      <option value="rows">Sort: Rows Returned</option>
                    </select>
                  </div>

                  {/* Table */}
                  <div className="border border-slate-800 rounded-xl overflow-hidden bg-slate-900/40">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-900 text-slate-400 border-b border-slate-800">
                        <tr>
                          <th className="p-3">Normalized SQL</th>
                          <th className="p-3 w-20">Type</th>
                          <th className="p-3 w-24 text-right">Calls</th>
                          <th className="p-3 w-28 text-right">Total (ms)</th>
                          <th className="p-3 w-28 text-right">Mean (ms)</th>
                          <th className="p-3 w-24 text-right">Rows</th>
                          <th className="p-3 w-24 text-center">Findings</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {queries.length === 0 ? (
                          <tr>
                            <td colSpan={7} className="p-8 text-center text-slate-500">
                              No queries collected yet. Click <strong>Collect Workload</strong> to sample pg_stat_statements.
                            </td>
                          </tr>
                        ) : (
                          queries.map((q) => (
                            <tr
                              key={q.id}
                              onClick={async () => {
                                const detail = await api.getQueryDetail(selectedConn.id, q.id);
                                setSelectedQuery(detail);
                              }}
                              className="hover:bg-slate-800/50 cursor-pointer"
                            >
                              <td className="p-3 font-mono text-[11px] text-slate-200 max-w-md truncate">
                                {q.normalized_sql}
                              </td>
                              <td className="p-3">
                                <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px]">
                                  {q.query_type}
                                </span>
                              </td>
                              <td className="p-3 text-right font-mono">
                                {q.latest_stats?.calls.toLocaleString() ?? "-"}
                              </td>
                              <td className="p-3 text-right font-mono text-amber-300">
                                {q.latest_stats ? q.latest_stats.total_exec_time_ms.toFixed(1) : "-"}
                              </td>
                              <td className="p-3 text-right font-mono">
                                {q.latest_stats ? q.latest_stats.mean_exec_time_ms.toFixed(2) : "-"}
                              </td>
                              <td className="p-3 text-right font-mono">
                                {q.latest_stats?.rows.toLocaleString() ?? "-"}
                              </td>
                              <td className="p-3 text-center">
                                {q.findings_count > 0 ? (
                                  <span className="px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30">
                                    {q.findings_count}
                                  </span>
                                ) : (
                                  <span className="text-slate-600">0</span>
                                )}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {activeTab === "schema" && (
                <div className="space-y-4">
                  {!schema ? (
                    <div className="p-8 text-center text-xs text-slate-500 border border-dashed border-slate-800 rounded-xl">
                      No schema extracted yet. Click <strong>Extract Schema</strong> above.
                    </div>
                  ) : (
                    schema.schema_payload.schemas.map((s) => (
                      <div key={s.name} className="space-y-3">
                        <h3 className="text-xs uppercase tracking-wider text-emerald-400 font-semibold">
                          Schema: {s.name}
                        </h3>
                        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                          {s.tables.map((t) => (
                            <div
                              key={t.name}
                              className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3"
                            >
                              <div className="flex items-center justify-between">
                                <span className="font-semibold text-sm text-white">{t.name}</span>
                                <span className="text-[11px] text-slate-400 font-mono">
                                  ~{t.approx_row_count.toLocaleString()} rows · {(t.total_bytes / 1024).toFixed(1)} KB
                                </span>
                              </div>
                              <div className="flex gap-3 text-[11px] text-slate-400">
                                <span>Seq Scans: <strong className="text-amber-300">{t.seq_scan}</strong></span>
                                <span>Idx Scans: <strong className="text-emerald-300">{t.idx_scan}</strong></span>
                                <span>Indexes: <strong>{t.indexes.length}</strong></span>
                              </div>
                              <div className="text-[11px] font-mono text-slate-300 space-y-1 max-h-36 overflow-y-auto border-t border-slate-800 pt-2">
                                {t.columns.map((col) => (
                                  <div key={col.name} className="flex justify-between">
                                    <span>
                                      {col.name}
                                      {t.primary_key.includes(col.name) && (
                                        <span className="ml-1 text-[10px] text-amber-400">PK</span>
                                      )}
                                    </span>
                                    <span className="text-slate-500">
                                      {col.data_type} {col.is_nullable ? "NULL" : "NOT NULL"}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}

              {activeTab === "diagnostics" && (
                <div className="space-y-3">
                  {findings.length === 0 ? (
                    <div className="p-8 text-center text-xs text-slate-500 border border-dashed border-slate-800 rounded-xl">
                      No diagnostic findings yet. Collect workload & schema, then click <strong>Run Diagnostics</strong>.
                    </div>
                  ) : (
                    findings.map((f) => (
                      <div
                        key={f.id}
                        className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span
                              className={`text-[10px] uppercase px-2 py-0.5 rounded-full border font-semibold ${
                                SEVERITY_COLORS[f.severity] || SEVERITY_COLORS.info
                              }`}
                            >
                              {f.severity}
                            </span>
                            <span className="text-[11px] font-mono text-slate-400">{f.rule_code}</span>
                          </div>
                          <span className="text-[11px] text-slate-500">{f.category}</span>
                        </div>
                        <h4 className="text-sm font-semibold text-white">{f.title}</h4>
                        <p className="text-xs text-slate-300">{f.summary}</p>
                        <p className="text-xs text-emerald-300/90 bg-emerald-500/10 border border-emerald-500/20 rounded-lg p-2.5">
                          <strong>Recommendation:</strong> {f.recommendation}
                        </p>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center text-slate-500 text-sm">
            Select or add a PostgreSQL connection to begin.
          </div>
        )}
      </main>

      {/* Query Detail Modal */}
      {selectedQuery && (
        <div
          onClick={() => setSelectedQuery(null)}
          className="fixed inset-0 bg-black/70 flex items-center justify-center p-4 z-50"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="bg-slate-900 border border-slate-700 rounded-2xl max-w-3xl w-full max-h-[85vh] overflow-y-auto p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold">Query Fingerprint Details</h3>
              <button onClick={() => setSelectedQuery(null)} className="text-slate-400 hover:text-white">
                <X size={18} />
              </button>
            </div>
            <pre className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-xs font-mono text-emerald-300 overflow-x-auto whitespace-pre-wrap">
              {selectedQuery.query.normalized_sql}
            </pre>
            {selectedQuery.history.length > 0 && (
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={selectedQuery.history}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="captured_at" tick={{ fontSize: 10, fill: "#94a3b8" }} />
                    <YAxis tick={{ fontSize: 10, fill: "#94a3b8" }} />
                    <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} />
                    <Line type="monotone" dataKey="mean_exec_time_ms" stroke="#34d399" name="Mean (ms)" />
                    <Line type="monotone" dataKey="total_exec_time_ms" stroke="#fbbf24" name="Total (ms)" />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
            <div className="space-y-2">
              <h4 className="text-xs uppercase tracking-wider text-slate-400">Diagnostics ({selectedQuery.findings.length})</h4>
              {selectedQuery.findings.map((f) => (
                <div key={f.id} className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs">
                  <div className="font-semibold text-amber-300">{f.title}</div>
                  <div className="text-slate-400 mt-1">{f.recommendation}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* New Connection Modal */}
      {showNewConn && (
        <div
          onClick={() => setShowNewConn(false)}
          className="fixed inset-0 bg-black/70 flex items-center justify-center p-4 z-50"
        >
          <form
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleCreateConnection}
            className="bg-slate-900 border border-slate-700 rounded-2xl max-w-md w-full p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold">Connect PostgreSQL (Read-Only)</h3>
              <button type="button" onClick={() => setShowNewConn(false)} className="text-slate-400">
                <X size={18} />
              </button>
            </div>
            {(["name", "host", "database", "username", "password"] as const).map((field) => (
              <div key={field}>
                <label className="block text-[11px] uppercase text-slate-400 mb-1">{field}</label>
                <input
                  type={field === "password" ? "password" : "text"}
                  required
                  value={connForm[field]}
                  onChange={(e) => setConnForm({ ...connForm, [field]: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs"
                />
              </div>
            ))}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-[11px] uppercase text-slate-400 mb-1">Port</label>
                <input
                  type="number"
                  required
                  value={connForm.port}
                  onChange={(e) => setConnForm({ ...connForm, port: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] uppercase text-slate-400 mb-1">Timeout (ms)</label>
                <input
                  type="number"
                  required
                  value={connForm.statement_timeout_ms}
                  onChange={(e) => setConnForm({ ...connForm, statement_timeout_ms: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs"
                />
              </div>
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold"
            >
              Save Read-Only Connection
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
