import { Sessions, Outcome, policies, words } from "./Owner";
import { useEffect, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Box,
  CheckCircle2,
  ChevronRight,
  Clock3,
  History,
  MonitorPlay,
  RotateCcw,
  Server,
  ShieldCheck,
  TriangleAlert,
  Radio,
  Route,
  Layers,
  ScanLine,
} from "lucide-react";
import { Mark } from "./Overview";

type Company = "retail" | "saas";
type Connection = { id: string; alias: Company };
type Row = {
  id: string;
  cid: string;
  state: string;
  created: string;
  reason: string;
  updated: string;
};
type Sample = {
  id: string;
  created: string;
  kind: string;
  reading: {
    metrics: Record<string, number>;
    revision: number;
    sku?: number;
    state: Record<string, number>;
  };
};
type Move = { tool: string; amount: number };
type Operation = {
  id: string;
  inverse: number;
  status: string;
  request: Move;
  receipt?: Sample["reading"];
  evidence?: string[];
  passed?: number;
  checked?: string;
  verdict?: string;
};
type Flow = Row & {
  plan: {
    metric: string;
    units: string;
    before: number;
    target: number;
    mode: string;
    provider?: string;
    evidence: string[];
    order: string[];
    workflow?: { action: Move; policy: string };
    options: {
      id: string;
      action?: Move;
      after?: number;
      reason: string;
      score?: number;
      attempts?: number;
      passes?: number;
    }[];
  };
  operations: Operation[];
  evidence: (Sample | null)[];
  timeline: { kind: string; created_at: string }[];
};
type Props = {
  run: string;
  snapshot: unknown;
  request: (s: string) => Promise<any>;
  company?: Company;
  presentation?: boolean;
};
const stamp = (s?: string) =>
  s
    ? new Date(s).toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
        second: "2-digit",
      })
    : "Time unavailable";
const domain = { retail: "Retail", saas: "SaaS" };
export const review = (run: string, company?: string, id?: string) =>
  "/present?" +
  new URLSearchParams({
    run,
    ...(company ? { company } : {}),
    ...(id ? { workflow: id } : {}),
  });
const describe = (a?: Move) =>
  !a
    ? "No proposed change"
    : a.tool === "allocate"
      ? `Move ${a.amount} ${a.amount === 1 ? "item" : "items"} from reserve`
      : a.tool === "scale_up"
        ? `Add ${a.amount} ${a.amount === 1 ? "worker" : "workers"}`
        : a.tool.replaceAll("_", " ") + " × " + a.amount;

export function decision(f: Flow, company: Company) {
  const p = f.plan,
    retail = company === "retail";
  if (
    !p ||
    p.metric !== (retail ? "shortage" : "backlog_growth") ||
    p.units !== (retail ? "items" : "jobs_per_tick") ||
    ![p.before, p.target].every(Number.isFinite) ||
    ![
      p.options,
      p.order,
      p.evidence,
      f.operations,
      f.timeline,
      f.evidence,
    ].every(Array.isArray)
  )
    return null;
  const unit = retail ? "items" : "jobs per tick",
    metric = retail ? "Projected shortage" : "Backlog growth";
  const forward = f.operations.find((x) => !x.inverse),
    inverse = f.operations.find((x) => x.inverse);
  const samples = (ids?: string[]) =>
    Array.from(new Set(ids || []))
      .map((id) => f.evidence.find((s) => s?.id === id))
      .filter(
        (s): s is Sample =>
          !!s && Number.isFinite(s.reading?.metrics?.[p.metric]),
      );
  const source = samples(p.evidence),
    last = source.at(-1)?.reading;
  const checks = (op?: Operation) =>
    samples(op?.evidence).filter(
      (s) =>
        s.kind === (op?.inverse ? "restore" : "verification") &&
        s.reading.revision === op?.receipt?.revision,
    );
  const fresh = checks(forward),
    restore = checks(inverse);
  const values = (rows: Sample[]) =>
    rows.map((s) => s.reading.metrics[p.metric]);
  const measured = values(fresh),
    restored = values(restore);
  const applied = !!forward?.receipt && forward.receipt.revision != null;
  const verified =
    f.state === "verified" &&
    forward?.status === "verified" &&
    forward.passed === 1 &&
    applied &&
    measured.length === 2 &&
    measured.every((v) => v === measured[0] && v <= p.target) &&
    p.before > p.target &&
    !inverse;
  const undone =
    f.state === "compensated" &&
    applied &&
    forward?.passed === 0 &&
    measured.length === 2 &&
    inverse?.passed === 1 &&
    !!inverse.receipt &&
    restored.length === 2 &&
    restored.every((v) => v === p.before);
  const preview = f.state === "preview",
    current = [
      "executing",
      "restoring",
      "proposed",
      "pending",
      "applied",
      "compensating",
    ].includes(f.state);
  const status = verified
    ? "Verified · goal met"
    : undone
      ? "Restored · goal missed"
      : preview
        ? "Preview · unverified"
        : "Unverified";
  const value = undone ? restored[1] : measured.at(-1);
  const title = verified
    ? retail
      ? "Projected shortage fell"
      : "Backlog growth " + (value === 0 ? "stopped" : "fell")
    : undone
      ? "The change was reversed"
      : preview
        ? "Workflow preview"
        : current
          ? "Checking whether the change worked"
          : f.state === "escalated"
            ? "A reviewer is needed"
            : "No verified outcome";
  const action =
    applied && forward.request
      ? retail
        ? `Nexora moved ${forward.request.amount} reserve ${forward.request.amount === 1 ? "item" : "items"}${last?.sku != null ? " to SKU " + last.sku : ""}.`
        : last?.state?.workers != null &&
            forward.receipt?.state?.workers != null
          ? `Nexora increased capacity from ${last.state.workers} to ${forward.receipt.state.workers} workers.`
          : `Nexora added ${forward.request.amount} workers.`
      : "No action receipt is available.";
  const context = undone
    ? `The change missed the goal at ${measured.at(-1)} ${unit}. Nexora restored the checkpoint.`
    : verified
      ? retail
        ? "The gap between forecast demand and stock narrowed."
        : value === 0
          ? (last?.state?.arrival_rate != null
              ? last.state.arrival_rate + " arrivals per tick. "
              : "") + "Existing jobs may still be waiting."
          : "The queue was still growing."
      : !applied
        ? f.reason
        : forward?.verdict || "Waiting for independent readings.";
  const proposal = p.options.find((o) => o.id === p.order[0]);
  const agent =
    p.provider?.startsWith("Gemini") && p.provider.includes("advisory ranking")
      ? "Gemini advice · local policy"
      : "Local rules";
  const proof = (v: number[]) =>
    v.length === 2 && v[0] === v[1]
      ? v[0] + " " + unit + " twice"
      : v.length
        ? v.join(" and ") + " " + unit
        : "No matching readings";
  const steps = [
    {
      name: "Trigger",
      icon: Radio,
      who: "Goal monitor",
      when: source.at(-1)?.created,
      ids: source.map((s) => s.id),
      done: !!source.length,
      text: source.length
        ? `${metric} measured ${proof(values(source))}. The limit was ${p.target} ${unit}.`
        : "No trigger readings attached.",
    },
    {
      name: "Plan",
      icon: Route,
      who: "Workflow planner",
      when: f.created,
      ids: [f.id],
      done: true,
      text: proposal
        ? describe(p.workflow?.action) +
          ". The simulation predicted " +
          proposal.after +
          " " +
          unit +
          ". " +
          (p.mode === "adaptive"
            ? "The planner ranked eligible actions by score."
            : "The planner compared permitted actions.")
        : "No action selected. " + f.reason,
    },
    {
      name: "Action",
      icon: Layers,
      who: "Sandbox executor",
      when: f.timeline.find((x) => x.kind === "workflow.applied")?.created_at,
      ids: forward ? [forward.id] : [],
      done: applied,
      text: action + (applied ? " The service confirmed the change." : ""),
    },
    {
      name: "Verify",
      icon: ScanLine,
      who: "Independent verifier",
      when: forward?.checked,
      ids: fresh.map((s) => s.id),
      done: measured.length === 2 && !!forward?.checked,
      text:
        proof(measured) +
        ". " +
        (forward?.verdict || "Verification is incomplete."),
    },
    ...(inverse
      ? [
          {
            name: "Restore",
            icon: RotateCcw,
            who: "Recovery verifier",
            when: inverse.checked,
            ids: restore.map((s) => s.id),
            done: undone,
            text:
              proof(restored) +
              ". " +
              (undone
                ? "The checkpoint was restored. The goal was missed."
                : "Restoration is unconfirmed."),
          },
        ]
      : []),
  ];
  return {
    f,
    p,
    company,
    unit,
    metric,
    verified,
    undone,
    status,
    title,
    value,
    action,
    context,
    agent,
    steps,
    measured,
    restored,
    proof,
    applied,
  };
}
type Story = NonNullable<ReturnType<typeof decision>>;
function Chart({ s }: { s: Story }) {
  const rows: [string, number | undefined][] = [
    ["Before", s.p.before],
    [
      s.restored.length ? "Failed" : s.verified ? "After" : "Observed",
      s.measured.at(-1),
    ],
  ];
  if (s.restored.length) rows.push(["Restored", s.restored.at(-1)]);
  const high = Math.max(1, s.p.target, ...rows.map((x) => x[1] ?? 0));
  return (
    <div className="comparison">
      <div className="row">
        <b>{s.metric}</b>
        <small>{s.unit}</small>
      </div>
      {rows.map(([key, n]) => (
        <div className="readingBar" key={key} tabIndex={0}>
          <span className="barBubble">
            {key} ·{" "}
            {n == null
              ? "Waiting for a reading"
              : n === s.p.target
                ? "At target"
                : Math.abs(n - s.p.target) +
                  " " +
                  s.unit +
                  (n > s.p.target ? " above target" : " below target")}
          </span>
          <span>{key}</span>
          <div aria-hidden="true">
            <i style={{ transform: "scaleX(" + (n ?? 0) / high + ")" }} />
            <em style={{ left: (100 * s.p.target) / high + "%" }} />
          </div>
          <b>{n ?? "—"}</b>
        </div>
      ))}
      <div className="chartNote">
        <span>0 baseline</span>
        <span>
          Target ≤ {s.p.target} {s.unit}
        </span>
      </div>
    </div>
  );
}
function Narrative({
  s,
  run,
  full,
}: {
  s: Story;
  run: string;
  full?: boolean;
}) {
  const [index, set] = useState(0);
  const step = s.steps[index] || s.steps[0],
    p = s.p;
  const Heading = full ? "h1" : "h2";
  return (
    <>
      <section
        className={
          "resultStory " +
          (s.verified ? "met" : s.undone ? "restored" : "unconfirmed")
        }
      >
        <div className="summaryCopy">
          <div className="decisionLabel">
            {s.company === "retail" ? <Box size={18} /> : <Server size={18} />}
            {domain[s.company]} · Recorded decision{" "}
            <time>{stamp(s.f.created)}</time>
          </div>
          <Heading>{s.title}</Heading>
          <div className="bigChange">
            <b>{p.before}</b>
            <ArrowRight aria-label="to" />
            {s.undone && (
              <>
                <b className="failedValue">{s.measured.at(-1)}</b>
                <ArrowRight aria-label="restored to" />
              </>
            )}
            <b>{s.value ?? "—"}</b>
            <span>{s.unit}</span>
          </div>
          <p>
            {s.action} {s.context}
          </p>
          {!full && (
            <a
              className="primary reviewLink"
              href={review(run, s.company, s.f.id)}
            >
              <MonitorPlay size={18} />
              Review a decision
            </a>
          )}
        </div>
        <div className="proofSide">
          <Chart s={s} />
          <div className="proofText" role="status">
            {s.verified ? (
              <ShieldCheck />
            ) : s.undone ? (
              <RotateCcw />
            ) : (
              <TriangleAlert />
            )}
            <div>
              <b>{s.status}</b>
              <div>
                Independent checks ·{" "}
                {s.measured.length === 2
                  ? s.measured.join(" and ") + " " + s.unit
                  : s.proof(s.measured)}
              </div>
              {!!s.restored.length && (
                <div>After reversal · {s.proof(s.restored)}</div>
              )}
              {!s.verified && !s.undone && (
                <div>
                  {!s.applied
                    ? "Receipt missing"
                    : s.measured.length !== 2
                      ? "Two matching checks are required"
                      : s.f.reason}
                </div>
              )}
            </div>
          </div>
        </div>
      </section>
      {!full && (
        <div className="progressLine" aria-label="Recorded progress">
          {s.steps.map(({ name, done, icon: Icon, when }) => (
            <span
              key={name}
              className={done ? "reached" : ""}
              title={stamp(when)}
            >
              <Icon size={15} />
              {name}
              {done ? (
                <CheckCircle2 aria-label="Recorded" size={14} />
              ) : (
                <Clock3 aria-label="Unconfirmed" size={14} />
              )}
            </span>
          ))}
        </div>
      )}
      {full && (
        <section className="milestones">
          <div className="row">
            <h2>How Nexora decided</h2>
            <small>
              {policies[p.mode]} · {s.agent}
            </small>
          </div>
          <div
            className="stepTrack"
            role="group"
            aria-label="Review milestones"
          >
            {s.steps.map(({ name, icon: Icon, done }, j) => (
              <button
                key={name}
                aria-label={name}
                aria-description={done ? "Recorded" : "Awaiting evidence"}
                aria-pressed={index === j}
                onClick={() => set(j)}
              >
                <Icon size={18} />
                {name}
                {done && (
                  <CheckCircle2
                    key={name + "-done"}
                    size={16}
                    aria-hidden="true"
                  />
                )}
              </button>
            ))}
          </div>
          <div className="stepText">
            <div key={step.name} aria-live="polite">
              <small>
                {step.who} · {stamp(step.when)}
              </small>
              <p>{step.text}</p>
              <small>
                {step.ids.length
                  ? step.ids.length === 1
                    ? "1 supporting record"
                    : step.ids.length + " supporting records"
                  : "No evidence yet"}
              </small>
            </div>
            <div className="actions">
              <button disabled={!index} onClick={() => set(index - 1)}>
                <ArrowLeft size={16} />
                Back
              </button>
              <button
                className="primary"
                disabled={index === s.steps.length - 1}
                onClick={() => set(index + 1)}
              >
                Next
                <ArrowRight size={16} />
              </button>
            </div>
          </div>
          <details>
            <summary>What changed and how we checked it</summary>
            <Outcome flow={s.f} />
          </details>
          <details>
            <summary>Why this decision was made</summary>
            <h3>Recorded events</h3>
            {s.f.timeline.map((event, i) => (
              <div className="log" key={i}>
                <time>{stamp(event.created_at)}</time>
                {words(event.kind)}
              </div>
            ))}
            <h3>Other options considered</h3>
            <p>
              These are estimates. Nexora can only choose actions allowed by the
              business rules.{" "}
              {s.agent.includes("Gemini") ? "Gemini offered advice only." : ""}
            </p>
            {p.options.map((o) => (
              <div key={o.id} className="alternative">
                <b>{o.action ? describe(o.action) : "No change"}</b>
                <span>
                  {o.after ?? "—"} {s.unit}
                </span>
                <span>
                  {o.id === p.order[0]
                    ? "Selected"
                    : words(o.reason) || "Allowed"}{" "}
                </span>
              </div>
            ))}
          </details>
        </section>
      )}
    </>
  );
}

export function Decisions({
  run,
  snapshot,
  request,
  company,
  presentation,
}: Props) {
  const [data, save] = useState<{
    flow?: Flow;
    alias?: Company;
    options: (Row & { alias: Company })[];
  }>();
  const [error, warn] = useState("");
  const [retry, again] = useState(0);
  useEffect(() => {
    let active = true;
    const query = new URLSearchParams(location.search);
    const fid = presentation ? query.get("workflow") : null;
    const requested = company || (presentation ? query.get("company") : null);
    async function load() {
      const [board, list]: [{ connections: Connection[] }, { items: Row[] }] =
        await Promise.all([
          request("/business?run_id=" + run),
          request("/business/workflows?run_id=" + run),
        ]);
      const options = list.items.flatMap((x) => {
        const alias = board.connections.find((c) => c.id === x.cid)?.alias;
        return alias && alias in domain ? [{ ...x, alias }] : [];
      });
      const rows = options.filter((x) => !requested || x.alias === requested);
      const selected = fid
        ? rows.find((x) => x.id === fid)
        : rows.find((x) => x.state !== "preview") || rows[0];
      if (fid && !selected) throw Error();
      const flow: Flow | undefined = selected
        ? await request("/business/workflows/" + selected.id)
        : undefined;
      if (flow && (flow.cid !== selected?.cid || flow.id !== selected?.id))
        throw Error();
      if (!active) return;
      if (presentation && selected && (!fid || !requested))
        history.replaceState(
          history.state,
          "",
          review(run, selected.alias, selected.id),
        );
      save({ flow, alias: selected?.alias, options });
      warn("");
    }
    load().catch(() => {
      if (active)
        warn(
          "This decision is unavailable for the selected run. Check the workflow or choose another run.",
        );
    });
    return () => {
      active = false;
    };
  }, [run, snapshot, request, company, presentation, retry]);
  if (error)
    return (
      <p className="banner" role="alert">
        {error} <button onClick={() => again((n) => n + 1)}>Retry</button>{" "}
        <a href={review(run)}>Latest decision</a>
      </p>
    );
  if (!data) return <p role="status">Reading decision history…</p>;
  const s = data.flow && data.alias ? decision(data.flow, data.alias) : null;
  if (!s)
    return company && !data.flow ? null : (
      <section>
        <h2>
          {data.flow
            ? "Unsupported record · unverified"
            : "No recorded decision yet"}
        </h2>
        <p>
          {data.flow
            ? "Check the underlying evidence before drawing conclusions."
            : "An operator can connect a sandbox and preview a goal in Business. Monitoring continues independently."}
        </p>
        {!presentation && (
          <a className="primary reviewLink" href={review(run)}>
            <MonitorPlay size={18} />
            Review a decision
          </a>
        )}
        <a className="drawerReview" href={"/business?run=" + run}>
          Open Business <ChevronRight size={16} />
        </a>
      </section>
    );
  return (
    <>
      {presentation && (
        <div className="row chooser">
          <label>
            <History size={18} /> Decision history
            <select
              aria-label="Decision history"
              value={s.f.id}
              onChange={(e) => {
                const x = data.options.find((t) => t.id === e.target.value)!;
                location.assign(review(run, x.alias, x.id));
              }}
            >
              {data.options.map((x) => (
                <option key={x.id} value={x.id}>
                  {domain[x.alias]} · {words(x.state)} · {stamp(x.created)}
                </option>
              ))}
            </select>
          </label>
          <small>Judge presentation · Read only</small>
        </div>
      )}
      <Narrative key={s.f.id} s={s} run={run} full={presentation} />
    </>
  );
}

export function Presentation({
  runs,
  run,
  request,
  snapshot,
  disconnected,
  notice,
  available,
}: {
  runs: { id: string; status: string }[];
  run: string;
  request: Props["request"];
  snapshot: unknown;
  disconnected: string;
  notice: string;
  available: boolean;
}) {
  return (
    <div className="present">
      <div className="cinemaTop">
        <div className="brand">
          <Mark />
          Nexora
        </div>
        <Sessions
          runs={runs}
          id={run}
          request={request}
          enabled={available}
          href={review}
          readonly
        />
        <span className="recorded">
          <Clock3 size={16} />
          Recorded run
        </span>
        <small role="status">{disconnected || "Connected"}</small>
        <a href={"/?run=" + run}>
          <ArrowLeft size={16} /> Exit presentation
        </a>
      </div>
      <article id="workspace" tabIndex={-1}>
        {notice ? (
          <p role="alert">{notice}</p>
        ) : !runs.length ? (
          <p>
            {disconnected === "Connecting"
              ? "Checking recorded runs…"
              : "No run loaded. Exit presentation to start a sandbox run."}
          </p>
        ) : !runs.some((r) => r.id === run) ? (
          <p role="alert">Unknown run. Choose a saved run above.</p>
        ) : !available ? (
          <p>Business automation is unavailable.</p>
        ) : (
          <Decisions
            run={run}
            snapshot={snapshot}
            request={request}
            presentation
          />
        )}
      </article>
    </div>
  );
}
