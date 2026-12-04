import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity, ArrowDown, BookOpen, Braces, Check, ChevronRight, CircleHelp, Code2, ExternalLink, Info,
  Layers, LogOut, Play, Send, ShieldCheck, X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import GatewayPath from "./GatewayPath";
import Knowledge from "./Knowledge";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import { QrCode } from "lucide-react";
import { formatLatency, outcomeSentence, presets, shortId, statusLabel } from "./format";
import type { Preset } from "./format";
import type {
  ApiOperation, AuditEvent, PolicySummary, Simulation, Session, TaxonomyEntry, ToolCallRecord, ToolCatalogEntry,
} from "./types";

const knowledgePages = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
const workspacePages = ["Gateway Console", "Audit Trail"];

type CallValues = {
  tool: string; arguments: Record<string, unknown>; purpose: string; deadline: number; maxRetries: number; simulate: Simulation;
};

function Badge({ status }: { status: string }) {
  return <span className={`status status-${status}`}><span />{statusLabel(status)}</span>;
}

export default function App() {
  const [page, setPage] = useState("Gateway Console");
  const [key, setKey] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [catalog, setCatalog] = useState<ToolCatalogEntry[]>([]);
  const [taxonomy, setTaxonomy] = useState<TaxonomyEntry[]>([]);
  const [policy, setPolicy] = useState<PolicySummary | null>(null);
  const [records, setRecords] = useState<ToolCallRecord[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [runCount, setRunCount] = useState(0);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [tool, setTool] = useState("lookup_order");
  const [argsText, setArgsText] = useState('{\n  "order_id": "ORD-1001"\n}');
  const [purpose, setPurpose] = useState("Support agent checks an order status");
  const [deadline, setDeadline] = useState(2);
  const [maxRetries, setMaxRetries] = useState(1);
  const [simulate, setSimulate] = useState<Simulation>("none");
  const [module, setModule] = useState("gateway");
  const [source, setSource] = useState("");
  const [operations, setOperations] = useState<ApiOperation[]>([]);
  const [swagger, setSwagger] = useState(false);

  const api = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", "X-API-Key": key, ...init?.headers },
    });
    const data = await response.json();
    if (!response.ok) throw new Error(`${data.error?.code || response.status}: ${data.error?.message || "Request failed"}`);
    return data;
  }, [key]);

  useEffect(() => {
    if (!session) return;
    let disposed = false;
    void Promise.all([
      api<ToolCatalogEntry[]>("/api/v1/tools"), api<TaxonomyEntry[]>("/api/v1/taxonomy"),
      api<PolicySummary>("/api/v1/policy"), api<ToolCallRecord[]>("/api/v1/tool-calls"),
    ]).then(([tools, taxonomyList, policySummary, history]) => {
      if (disposed) return;
      setCatalog(tools); setTaxonomy(taxonomyList); setPolicy(policySummary); setRecords(history);
      setSelectedId((current) => current || history[0]?.id || "");
    }).catch((failure: unknown) => {
      if (!disposed) setError(failure instanceof Error ? failure.message : "Loading failed");
    });
    return () => { disposed = true; };
  }, [api, session]);

  useEffect(() => {
    if (page !== "Audit Trail" || !session) return;
    let disposed = false;
    api<AuditEvent[]>("/api/v1/audit").then((events) => { if (!disposed) setAudit(events); })
      .catch((failure: unknown) => { if (!disposed) setError(failure instanceof Error ? failure.message : "Audit loading failed"); });
    return () => { disposed = true; };
  }, [api, page, session, runCount]);

  useEffect(() => {
    if (page !== "Code Explained" || !session) return;
    let disposed = false;
    setSource("");
    api<{ source: string }>(`/api/v1/code/${module}`).then((result) => { if (!disposed) setSource(result.source); })
      .catch((failure: unknown) => { if (!disposed) setError(failure instanceof Error ? failure.message : "Source loading failed"); });
    return () => { disposed = true; };
  }, [api, module, page, session]);

  useEffect(() => {
    if (page !== "API Explorer") return;
    let disposed = false;
    api<{ paths: Record<string, Record<string, { summary?: string }>> }>("/openapi.json").then((schema) => {
      if (!disposed) setOperations(Object.entries(schema.paths).flatMap(([path, methods]) =>
        Object.entries(methods).filter(([method]) => ["get", "post"].includes(method))
          .map(([method, operation]) => ({ path, method, summary: operation.summary || path }))));
    }).catch((failure: unknown) => { if (!disposed) setError(failure instanceof Error ? failure.message : "OpenAPI loading failed"); });
    return () => { disposed = true; };
  }, [api, page]);

  const connect = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/session", { headers: { "X-API-Key": keyDraft } });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || "Connection failed");
      setKey(keyDraft); setKeyDraft(""); setSession(result);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Connection failed"); }
    finally { setBusy(false); }
  };

  const submit = async (values: CallValues) => {
    if (!session) return;
    setBusy(true); setError("");
    try {
      const record = await api<ToolCallRecord>("/api/v1/tool-calls", {
        method: "POST",
        headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({
          tool: values.tool, arguments: values.arguments, tenant_id: session.tenant_id, caller_id: session.caller_id,
          purpose: values.purpose, deadline_seconds: values.deadline, max_retries: values.maxRetries, simulate: values.simulate,
        }),
      });
      setSelectedId(record.id);
      setRecords((previous) => [record, ...previous.filter((item) => item.id !== record.id)]);
      setRunCount((count) => count + 1);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Submission failed"); }
    finally { setBusy(false); }
  };

  const sendForm = () => {
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(argsText || "{}");
    } catch {
      setError("Arguments must be valid JSON. Nothing was sent.");
      return;
    }
    void submit({ tool, arguments: parsed, purpose, deadline, maxRetries, simulate });
  };

  const runPreset = (preset: Preset) => {
    setTool(preset.tool);
    setArgsText(JSON.stringify(preset.arguments, null, 2));
    setDeadline(preset.deadline ?? 2);
    setMaxRetries(preset.maxRetries ?? 1);
    setSimulate(preset.simulate ?? "none");
    setPurpose(`Demo: ${preset.label}`);
    void submit({
      tool: preset.tool, arguments: preset.arguments, purpose: `Demo: ${preset.label}`,
      deadline: preset.deadline ?? 2, maxRetries: preset.maxRetries ?? 1, simulate: preset.simulate ?? "none",
    });
  };

  const selected = records.find((item) => item.id === selectedId) || records[0];
  const selectedEntry = catalog.find((entry) => entry.tool.name === tool);
  const allowedCount = catalog.filter((entry) => entry.allowed_for_caller).length;
  const refused = records.filter((item) => item.decision?.outcome === "deny" || item.status === "rejected").length;
  const nav = (label: string, Icon: LucideIcon, sub = false) => (
    <button key={label} className={`nav-item ${page === label ? "active" : ""} ${sub ? "sub" : ""}`}
      aria-current={page === label ? "page" : undefined} onClick={() => setPage(label)}>
      <Icon size={17} /><span>{label}</span>{page === label && <span className="nav-indicator" />}
    </button>
  );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-icon"><Layers size={23} /></div><div>AGENT<span>ENGINEERING LABS</span></div></div>
        <div className="project-switch"><span className="project-icon">19</span><div>Tool Gateway<small>Volume 05 / Project 19</small></div><ChevronRight size={15} /></div>
        <nav aria-label="Main navigation">
          <span className="nav-label">WORKSPACE</span>
          {workspacePages.map((label, index) => nav(label, [Send, QrCode, Activity][index]))}
          <span className="nav-label knowledge-label"><BookOpen size={13} /> KNOWLEDGE BASE</span>
          {knowledgePages.map((label, index) => nav(label, [Info, QrCode, Code2, Layers, BookOpen, Braces][index], true))}
        </nav>
        <div className="sidebar-bottom">
          {nav("Check My Understanding", CircleHelp)}
          <div className="environment"><span className={`connection-dot ${session ? "online" : ""}`} />
            <div>{session ? `Connected as ${session.role}` : "Workspace disconnected"}<small>{session ? session.tenant_id : "Connect with your API key"}</small></div>
            {session && <button className="icon-button" aria-label="Disconnect" onClick={() => {
              setKey(""); setSession(null); setCatalog([]); setRecords([]); setAudit([]); setSource(""); setSelectedId("");
            }}><LogOut size={15} /></button>}</div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar"><div>Projects <ChevronRight size={13} /> <span>P19</span><ChevronRight size={13} /><strong>{page}</strong></div>
          <span className="top-label"><ShieldCheck size={14} /> Deny by default</span></header>
        <main>
          {error && <div className="error-banner" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError("")}><X size={16} /></button></div>}
          {!session && <form className="connection-card card" onSubmit={(event) => { void connect(event); }}>
            <div><strong>Connect to your learning workspace</strong><p>Use P19_API_KEY from your local .env (operator), or P19_VIEWER_KEY (viewer). The key stays in memory and is cleared on refresh.</p></div>
            <label className="sr-only" htmlFor="api-key">API key</label>
            <input id="api-key" type="password" autoComplete="off" placeholder="Enter your API key" value={keyDraft} onChange={(event) => setKeyDraft(event.target.value)} required />
            <button className="primary" disabled={busy}>{busy ? "Connecting..." : "Connect"}</button>
          </form>}

          {page === "Gateway Console" && <section className="fade-in">
            <div className="page-title"><div><span className="eyebrow">PROJECT 19 / TOOLS</span><h1>Call a tool through the gateway</h1>
              <p>Every call passes the same gates. Pick a preset to see an allow or a deny, then read the evidence beside the animated path.</p></div>
              <span className="chapter-tag"><BookOpen size={14} /> Chapter 14</span></div>
            <div className="stat-grid">
              {[["REGISTERED TOOLS", String(catalog.length).padStart(2, "0"), "Adapters behind the gateway", Layers],
                ["ALLOWED FOR YOU", String(allowedCount).padStart(2, "0"), `Role: ${session?.role ?? "-"}`, ShieldCheck],
                ["REFUSED OR REJECTED", String(refused).padStart(2, "0"), "In your recent calls", Check],
                ["POLICY VERSION", policy?.policy_version ?? "-", `${policy?.rate_limit.capacity ?? "-"} calls burst`, Send]].map(([label, value, caption, Icon]) => {
                const MetricIcon = Icon as LucideIcon;
                return <article className="stat-card" key={String(label)}><span>{String(label)}<MetricIcon size={16} /></span><strong>{String(value)}</strong><small>{String(caption)}</small></article>;
              })}
            </div>
            <div className="preset-row" aria-label="Demo presets">
              {presets.map((preset) => (
                <button key={preset.id} className={`preset ${preset.expects}`} disabled={!session || busy} onClick={() => runPreset(preset)}>
                  <span className="preset-dot" />{preset.label}
                </button>
              ))}
            </div>
            <div className="lab-grid">
              <article className="card configuration">
                <div className="card-heading"><div><span className="eyebrow">01 / COMPOSE</span><h2>Tool call</h2></div><Send size={20} className="teal" /></div>
                <label className="purpose-label">Tool
                  <select aria-label="Tool" value={tool} onChange={(event) => setTool(event.target.value)}>
                    {catalog.map((entry) => <option key={entry.tool.name} value={entry.tool.name}>
                      {entry.tool.name}{entry.allowed_for_caller ? "" : " (not allowed for you)"}</option>)}
                    {!catalog.some((entry) => entry.tool.name === tool) && <option value={tool}>{tool} (unregistered)</option>}
                  </select></label>
                {selectedEntry && <p className="muted small tool-note">{selectedEntry.tool.description}
                  {" "}<span className="chip">{selectedEntry.tool.annotations.readOnlyHint ? "read-only" : "write"}</span>
                  {" "}<span className={`chip ${selectedEntry.allowed_for_caller ? "" : "chip-deny"}`}>{selectedEntry.allowed_for_caller ? "allowed" : selectedEntry.reason}</span></p>}
                <label className="purpose-label">Arguments (JSON)
                  <textarea aria-label="Arguments" rows={5} className="json-input" value={argsText} onChange={(event) => setArgsText(event.target.value)} /></label>
                <div className="form-grid">
                  <label>Deadline (seconds)<input aria-label="Deadline (seconds)" type="number" min={0.1} max={10} step={0.1} value={deadline} onChange={(event) => setDeadline(Number(event.target.value))} /></label>
                  <label>Max retries (reads)<input aria-label="Max retries" type="number" min={0} max={2} value={maxRetries} onChange={(event) => setMaxRetries(Number(event.target.value))} /></label>
                  <label>Simulate (operator)<select aria-label="Simulate" value={simulate} disabled={session?.role !== "operator"} onChange={(event) => setSimulate(event.target.value as Simulation)}>
                    <option value="none">none</option><option value="transient_once">transient once</option><option value="timeout">timeout</option><option value="unavailable">unavailable</option></select></label>
                </div>
                <label className="purpose-label">Purpose<input value={purpose} minLength={5} maxLength={200} onChange={(event) => setPurpose(event.target.value)} /></label>
                <div className="boundary-note"><ShieldCheck size={15} /><p>Arguments are untrusted. Validation errors never echo them. The idempotency key is generated per submission.</p></div>
                <button className="primary send-button" disabled={!session || busy} onClick={sendForm}><Play size={13} /> {busy ? "Running through gateway..." : "Send through gateway"}</button>
              </article>
              <div className="stack">
                <GatewayPath record={selected} running={busy} runKey={`${selected?.id ?? "none"}-${runCount}-${busy}`} />
                <ResultPanel record={selected} />
              </div>
            </div>
            {records.length > 0 && <div className="card history-mini">
              <h2>Recent calls</h2>
              <ol>{records.slice(0, 8).map((item) => <li key={item.id}>
                <button className="text-button" onClick={() => setSelectedId(item.id)} aria-current={item.id === selected?.id ? "true" : undefined}>
                  {item.tool} <small>{shortId(item.id)}</small></button>
                <Badge status={item.status} /></li>)}</ol>
            </div>}
          </section>}

          {page === "Audit Trail" && <section className="fade-in">
            <div className="section-heading"><span className="eyebrow">OBSERVE / AUDIT / VERIFY</span><h1>Audit Trail</h1>
              <p>Structured events for your tenant. Operators see every caller. Viewers see their own calls. Arguments appear only as digests and key names.</p></div>
            <div className="card history-table">
              {audit.length === 0 ? <div className="empty"><Activity /><h3>No audit events yet</h3><p>Run a preset in the Gateway Console.</p></div> :
                <table><thead><tr><th>When</th><th>Event</th><th>Tool</th><th>Decision</th><th>Code</th><th>Caller</th><th>Args digest</th></tr></thead><tbody>
                  {audit.map((event) => <tr key={event.id}>
                    <td>{new Date(event.created_at).toLocaleTimeString()}<small>{shortId(event.request_id, 12)}</small></td>
                    <td><code>{event.event_type}</code></td>
                    <td>{event.tool}<small>{event.action_class ?? "unregistered"}</small></td>
                    <td>{event.decision ?? "-"}<small>{event.status ? statusLabel(event.status) : ""}</small></td>
                    <td>{event.code ? <code>{event.code}</code> : "-"}</td>
                    <td>{event.caller_id}</td>
                    <td><code>{shortId(event.args_sha256, 12)}</code><small>{event.arg_keys.join(", ") || "no keys"}</small></td>
                  </tr>)}</tbody></table>}
            </div>
          </section>}

          {page === "API Explorer" && <section className="fade-in">
            <div className="page-title"><div><span className="eyebrow">VERSIONED CONTRACTS / OPENAPI 3.1</span><h1>API Explorer</h1><p>Every endpoint below is loaded from the running backend's OpenAPI schema.</p></div>
              <a className="secondary" href="/docs" target="_blank" rel="noreferrer">Open Swagger <ExternalLink size={14} /></a></div>
            <div className="notice">Send X-API-Key on protected routes. POST /api/v1/tool-calls also requires Idempotency-Key. Tenant and caller must match the credential. Swagger authorization is separate and is not persisted.</div>
            <div className="api-list">{operations.map((operation) => <article className="card api-row" key={`${operation.method}${operation.path}`}>
              <span className={`http-method ${operation.method}`}>{operation.method.toUpperCase()}</span><div><code>{operation.path}</code><p>{operation.summary}</p></div><Braces size={18} className="muted" />
            </article>)}</div>
            <button className="primary" onClick={() => setSwagger(!swagger)}>{swagger ? "Hide" : "Show"} interactive Swagger <ArrowDown size={15} /></button>
            {swagger && <iframe className="swagger-frame" title="Interactive Swagger API documentation" src="/docs" />}
            <div className="knowledge-grid api-examples">
              <article className="card"><h2>Error taxonomy</h2>
                <table className="taxonomy"><thead><tr><th>Category</th><th>Retry</th><th>Meaning</th></tr></thead><tbody>{taxonomy.map((entry) =>
                  <tr key={entry.category}><td><code>{entry.category}</code></td><td>{entry.retryable ? "yes" : "no"}</td><td>{entry.meaning}</td></tr>)}</tbody></table></article>
              <article className="card"><h2>Call a tool</h2><pre>{JSON.stringify({
                tool: "lookup_order", arguments: { order_id: "ORD-1001" }, tenant_id: session?.tenant_id || "learning-lab",
                caller_id: session?.caller_id || "local-engineer", purpose: "Support agent checks an order", deadline_seconds: 2, max_retries: 1, simulate: "none",
              }, null, 2)}</pre></article>
            </div>
          </section>}

          {knowledgePages.filter((label) => label !== "API Explorer" && label !== "From the Book").includes(page) &&
            <Knowledge page={page} module={module} setModule={setModule} source={source} demo={records.find((item) => item.tool === "lookup_order") ?? null} />}
          {page === "From the Book" && <BookLink />}
        {page === "Check My Understanding" && <Quiz />}
          <footer><span>P19 / Tool Gateway</span><span>Learning project. Fixture tools by default. No production certification.</span></footer>
        </main>
      </div>
    </div>
  );
}

function ResultPanel({ record }: { record: ToolCallRecord | undefined }) {
  if (!record) return <article className="card evidence-panel"><div className="empty"><ShieldCheck size={40} strokeWidth={1.2} /><h3>No call yet.</h3>
    <p>Send a preset to see the decision, stage evidence and result.</p></div></article>;
  return (
    <article className="card evidence-panel">
      <div className="card-heading"><div><span className="eyebrow">EVIDENCE</span><h2>{record.tool}</h2></div><Badge status={record.status} /></div>
      <p className="outcome-sentence">{outcomeSentence(record)}</p>
      <div className="mini-metrics">
        <div><strong>{formatLatency(record.latency_ms)}</strong><span>gateway latency</span></div>
        <div><strong>{record.attempts}</strong><span>attempts</span></div>
        <div><strong>{record.action_class ?? "-"}</strong><span>action class</span></div>
      </div>
      <h3 className="panel-subheading">Stages</h3>
      <ol className="evidence-list">{record.stages.map((stage) => (
        <li key={stage.name}><span className={`step-check stage-${stage.outcome}`}>{stage.outcome === "pass" ? <Check size={12} /> : <X size={12} />}</span>
          <div><strong>{stage.name}</strong> <small>{stage.outcome}{stage.code ? ` · ${stage.code}` : ""}</small>
            {stage.detail && <small>{stage.detail}</small>}</div></li>))}</ol>
      {record.result && <>
        <h3 className="panel-subheading">Result (MCP CallToolResult)</h3>
        <pre className="output-block" aria-label="Tool result">{record.result.content.map((item) => item.text).join("\n")}</pre>
        <p className="muted small">isError: {String(record.result.isError)}</p>
      </>}
      {record.error && <div className="error-card" role="status"><strong>{record.error.category}</strong><code>{record.error.code}</code>
        <p>{record.error.message}</p><small>Retryable: {record.error.retryable ? "yes" : "no"}.</small></div>}
      <div className="receipt-footer"><span>Trace {record.trace_id.slice(0, 16)}</span><span>Key {shortId(record.idempotency_key, 8)}</span></div>
    </article>
  );
}
