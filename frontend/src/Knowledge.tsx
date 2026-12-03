import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, ShieldCheck } from "lucide-react";
import GatewayPath, { OutcomeMap } from "./GatewayPath";
import { glossary, tools } from "./knowledge-data";
import type { ToolCallRecord } from "./types";

export const sourceModules = [
  "gateway", "allowlist", "schema", "payload", "ratelimit", "timeout", "redaction", "audit",
  "tool_base", "lookup_order", "search_kb", "create_ticket", "contracts", "db", "main",
] as const;

const moduleCaptions: Record<string, string> = {
  gateway: "The one ordered pipeline: rate limit, idempotent begin, policy, validation, audit intent, execution, redaction and audit completion.",
  allowlist: "Policy: deny-by-default allowlist. Unknown and forbidden tools return the same code.",
  schema: "Policy: JSON Schema validation. Messages carry pointers and keywords, never submitted values.",
  payload: "Policy: argument size and nesting-depth bounds, checked iteratively.",
  ratelimit: "Policy: token bucket per tenant, caller and tool. Per process; a shared limiter is deferred.",
  timeout: "Policy: deadline clamp, bounded retries for reads only, and backoff that must fit the budget.",
  redaction: "Policy: masks secrets and e-mail addresses in results, audit fields and logs.",
  audit: "Structured audit events holding digests and key names, never argument values.",
  tool_base: "Tool adapter base: MCP-style definition, fault injection, and the untrusted-content contract.",
  lookup_order: "Read adapter: minimised order status, tenant scoped, personal fields never returned.",
  search_kb: "Read adapter: knowledge-base search whose results are untrusted and fenced.",
  create_ticket: "Write adapter: one ticket per tenant, tool and key, recorded in the side-effect ledger.",
  contracts: "Versioned Pydantic contracts, the MCP-aligned result shape and the error taxonomy.",
  db: "Durable records: idempotent tool calls, append-only audit events and the side-effect ledger.",
  main: "FastAPI routes, authentication, identity checks, body limits and the allowlisted source endpoint.",
};

export function Lifecycle() {
  return (
    <div className="architecture" aria-label="A tool call moves through five gates">
      {[
        ["01", "Authenticate", "Key sets tenant and role"],
        ["02", "Policy", "Allowlist, size, depth, rate"],
        ["03", "Validate", "JSON Schema, no echo"],
        ["04", "Execute", "Deadline, retry, unknown outcome"],
        ["05", "Audit", "Intent first, outcome after"],
      ].map(([number, title, caption], index) => (
        <div className="arch-pair" key={number}>
          <div className={`arch-node node-${index}`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
          {index < 4 && <ArrowRight className="flow-arrow" size={18} />}
        </div>
      ))}
    </div>
  );
}

export default function Knowledge({ page, module, setModule, source, demo }: {
  page: string; module: string; setModule: (module: string) => void; source: string; demo?: ToolCallRecord | null;
}) {
  return (
    <section className="fade-in">
      <div className="section-heading"><span className="eyebrow">KNOWLEDGE BASE / P19</span>
        <h1>{page}</h1><p>Every tool call crosses one gate in a fixed order. Learn what each gate proves.</p></div>
      {page === "About this Project" && (
        <>
          <article className="hero knowledge-hero">
            <div>
              <span className="pill">CHAPTER 14 / TOOLS</span>
              <h2>One gateway.<br />Every tool.<br />Deny by default.</h2>
              <p>Expose typed tools behind one enforcement point. Validation, allowlists, limits, deadlines, redaction and audit run in a fixed order. Denials are evidence, not silence.</p>
            </div>
            <ShieldCheck size={100} strokeWidth={1} />
          </article>
          <GatewayPath record={demo ?? null} runKey={demo?.id ?? "about"} />
          <Lifecycle />
          <OutcomeMap />
          <div className="knowledge-grid">
            <article className="card"><BookOpen className="teal" /><h2>MCP-shaped calls</h2>
              <p>A call names a tool and passes arguments. The result has content, optional structuredContent and isError. Execution failures are results, as the MCP specification describes.</p></article>
            <article className="card"><ShieldCheck className="teal" /><h2>Deny by default</h2>
              <p>Tenant allowlists and role action classes decide what may run. Unknown tools get the same answer as forbidden ones.</p></article>
            <article className="card"><Layers className="teal" /><h2>Untrusted content stays data</h2>
              <p>Knowledge-base text is fenced and flagged. Instructions inside a document cannot widen a caller's permissions.</p></article>
            <article className="card"><CheckCircle2 className="teal" /><h2>Honest outcomes</h2>
              <p>A write that times out is unknown_outcome, not failed or succeeded. The key and the ledger make replay safe.</p></article>
          </div>
        </>
      )}
      {page === "Term Glossary" && (
        <div className="glossary-grid">
          {glossary.map(([term, definition], index) => (
            <article className="card" key={term}><span className="term-number">{String(index + 1).padStart(2, "0")}</span>
              <h2>{term}</h2><p>{definition}</p></article>
          ))}
        </div>
      )}
      {page === "Tools & Frameworks" && (
        <div className="tools-grid">
          {tools.map(([name, description, tag]) => (
            <article className="card tool-card" key={name}><span className="tag">{tag}</span><Layers size={24} className="teal" />
              <h2>{name}</h2><p>{description}</p></article>
          ))}
        </div>
      )}
      {page === "Code Explained" && (
        <>
          <div className="card code-intro"><Code2 className="teal" /><div><h2>Read the code that is actually running</h2>
            <p>These are allowlisted backend modules, read from the API process. Keys, environment files and fixtures outside the allowlist are never exposed.</p></div></div>
          <div className="tabs" role="tablist">
            {sourceModules.map((name) => (
              <button key={name} role="tab" aria-selected={module === name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}.py</button>
            ))}
          </div>
          <div className="code-caption">{moduleCaptions[module]}</div>
          <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
        </>
      )}
    </section>
  );
}
