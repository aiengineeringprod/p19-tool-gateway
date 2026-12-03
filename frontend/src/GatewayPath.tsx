import { CheckCircle2, ShieldX, Clock3 } from "lucide-react";
import { STAGES, pathStates, stageLabel, verdictOf } from "./format";
import type { NodeState } from "./format";
import type { ToolCallRecord } from "./types";

const captions: Record<NodeState, string> = {
  idle: "waiting",
  pass: "passed",
  deny: "refused here",
  fail: "failed here",
  skip: "not reached",
};

const verdictText = {
  allow: "ALLOW: the call passed every gate and reached the tool",
  deny: "DENY: refused before execution. The tool never ran",
  fail: "FAILED: the outcome is recorded. See the evidence panel",
  pending: "Waiting for a call to pass the gateway",
} as const;

type Props = {
  record?: Pick<ToolCallRecord, "status" | "stages"> | null;
  running?: boolean;
  runKey?: string;
};

/** Animated request path: authenticate, policy, validate, execute, audit. Motion is CSS only and is
 * disabled under prefers-reduced-motion, where the final states are shown immediately. */
export default function GatewayPath({ record, running = false, runKey = "idle" }: Props) {
  const states = pathStates(record);
  const verdict = running ? "pending" : verdictOf(record);
  return (
    <figure className="gateway-path card" aria-label="Request path through the tool gateway">
      <div className={`gp-track ${running ? "is-running" : ""}`} key={runKey}>
        <span className="gp-packet" aria-hidden="true" />
        {STAGES.map((name, index) => (
          <div className="gp-step" key={name}>
            <div
              className={`gp-node ${states[name]}`}
              data-state={states[name]}
              style={{ animationDelay: `${index * 0.32}s` }}
            >
              <span className="gp-index">{String(index + 1).padStart(2, "0")}</span>
              <strong>{stageLabel[name]}</strong>
              <small>{captions[states[name]]}</small>
              {states[name] === "pass" && <CheckCircle2 size={15} className="gp-icon" aria-hidden="true" />}
              {(states[name] === "deny" || states[name] === "fail") && <ShieldX size={15} className="gp-icon" aria-hidden="true" />}
              {states[name] === "idle" && running && <Clock3 size={15} className="gp-icon" aria-hidden="true" />}
            </div>
            {index < STAGES.length - 1 && <span className="gp-link" aria-hidden="true" />}
          </div>
        ))}
      </div>
      <figcaption className={`gp-verdict ${verdict}`} role="status">{verdictText[verdict]}</figcaption>
    </figure>
  );
}

/** Inline SVG: how a single call is classified and what a retry may do. */
export function OutcomeMap() {
  return (
    <figure className="outcome-map card" aria-label="Outcome map for reads and writes">
      <svg viewBox="0 0 780 230" role="img" aria-labelledby="outcome-title">
        <title id="outcome-title">A read may retry within the deadline. A write that times out becomes unknown outcome and is not retried.</title>
        <rect x="20" y="88" width="130" height="50" rx="10" className="om-node" />
        <text x="85" y="118" textAnchor="middle" className="om-label">Attempt</text>
        <path d="M150 113 H210" className="om-line" />
        <rect x="210" y="88" width="150" height="50" rx="10" className="om-node" />
        <text x="285" y="110" textAnchor="middle" className="om-label">Outcome</text>
        <text x="285" y="128" textAnchor="middle" className="om-sub">timeout or transient</text>
        <path d="M360 113 C420 113 420 52 480 52" className="om-line" />
        <path d="M360 113 C420 113 420 176 480 176" className="om-line" />
        <rect x="480" y="26" width="270" height="52" rx="10" className="om-read" />
        <text x="615" y="48" textAnchor="middle" className="om-label">Read tool</text>
        <text x="615" y="66" textAnchor="middle" className="om-sub">retry if budget and deadline allow</text>
        <rect x="480" y="150" width="270" height="52" rx="10" className="om-write" />
        <text x="615" y="172" textAnchor="middle" className="om-label">Write tool</text>
        <text x="615" y="190" textAnchor="middle" className="om-sub">never re-run: unknown_outcome</text>
        <text x="390" y="18" textAnchor="middle" className="om-caption">same deadline, different safety rule</text>
      </svg>
      <figcaption>Retries depend on the action class. Reads are idempotent by nature. Writes rely on the key and the ledger.</figcaption>
    </figure>
  );
}
