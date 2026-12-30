import { useEffect, useRef, useState } from "react";
import { ChevronDown, Download, X, ArrowRight } from "lucide-react";

export const policies: Record<string, string> = {
  adaptive: "Learn from results",
  fixed: "Follow fixed rules",
  observe: "Monitor only",
  preview: "Preview only",
};
export const words = (x: string) =>
  (
    ({
      "workflow.proposed": "A possible change was evaluated",
      "workflow.applied": "The service recorded the change",
      "workflow.changed": "The decision was updated",
      "workflow.verified": "Independent checks confirmed the result",
      "workflow.compensated": "The previous settings were restored",
      "workflow.escalated": "A person needs to review the result",
      "business.learned": "The outcome was saved for future decisions",
      "workflow.denied": "The safety rules blocked this change",
      "Two independent observations agree":
        "Both independent checks gave the same result",
      "Mandatory target missed": "Would miss the goal",
      "Fresh state missed prediction or target":
        "The actual result differed from the plan or missed the goal",
      "No permitted move meets the target":
        "No allowed change could reach this goal",
      restore_checkpoint: "Restore the last saved settings",
      switch_version: "Switch to another model version",
      forecast_bias: "Forecast was consistently off",
      scale_up: "Add workers",
      allocate: "Move reserve stock",
      compensated: "Previous settings restored",
      escalated: "Needs human review",
      abstained: "No safe change found",
      denied: "Change blocked",
      verified: "verified",
      malformed: "Invalid prediction",
      timeout: "No response in time",
    }) as Record<string, string>
  )[x] || x?.replaceAll("_", " ");
type Session = {
  namespace?: string;
  id: string;
  created_at?: string;
  mode?: string;
  review?: number;
  status: string;
};
const date = (r: Session) =>
  r.created_at
    ? new Date(r.created_at).toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "";
const key = (id: string) => "nexora.session.name." + id;
function nickname(id: string) {
  try {
    return localStorage.getItem(key(id)) || "";
  } catch {
    return "";
  }
}
export function nameSession(id: string, value: string) {
  try {
    if (value.trim()) localStorage.setItem(key(id), value.trim().slice(0, 44));
    else localStorage.removeItem(key(id));
    return true;
  } catch {
    return false;
  }
}
export function Sessions({
  runs,
  id,
  request,
  enabled,
  href,
  readonly = false,
}: {
  runs: Session[];
  id: string;
  request: (path: string) => Promise<any>;
  enabled: boolean;
  href: (id: string) => string;
  readonly?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, show] = useState(false),
    [filter, find] = useState(""),
    [edit, rename] = useState(""),
    [value, set] = useState(""),
    [error, warn] = useState("");
  const [titles, save] = useState<Record<string, string>>({});
  const recent = runs.filter((r) => r.id === id || runs.indexOf(r) < 3);
  useEffect(() => {
    let alive = true;
    async function scan() {
      for (const r of runs.filter((x, i) => open || x.id === id || i < 3)) {
        if (!alive) return;
        if (titles[r.id] || r.namespace?.startsWith("judge-")) continue;
        try {
          const [board, flows] = enabled
            ? await Promise.all([
                request("/business?run_id=" + r.id),
                request("/business/workflows?run_id=" + r.id),
              ])
            : [{ connections: [] }, { items: [] }];
          const retail = board.connections.some(
              (x: any) => x.alias === "retail",
            ),
            saas = board.connections.some((x: any) => x.alias === "saas");
          let label =
            retail && saas
              ? "Stock & service capacity"
              : retail
                ? "Stock planning"
                : saas
                  ? "Service capacity"
                  : "Model monitoring";
          if (flows.items.some((x: any) => x.state === "compensated"))
            label = "Rollback review";
          else if (board.connections.some((x: any) => x.status === "error"))
            label = "Connection issue";
          else if (!board.connections.length) {
            const incident = (await request("/runs/" + r.id + "/incidents"))
              .items[0];
            if (incident)
              label =
                incident.state === "escalated"
                  ? "Incident review"
                  : "Recovery test";
            else if (r.review) label = "Approval test";
          }
          if (alive) save((old) => ({ ...old, [r.id]: label }));
        } catch {
          /* Session date and policy remain available without the business service. */
        }
      }
    }
    scan();
    return () => {
      alive = false;
    };
  }, [runs, id, open, enabled, request]);
  const label = (r: Session) =>
    (r.namespace?.startsWith("judge-") ? "Judge demo" : "") ||
    nickname(r.id) ||
    titles[r.id] ||
    policies[r.mode || ""] ||
    "Monitoring";
  const display = (r: Session) => label(r) + " · " + date(r);
  const results = runs.filter((r) =>
    (
      display(r) +
      " " +
      titles[r.id] +
      " " +
      r.status +
      " " +
      policies[r.mode || ""]
    )
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  return (
    <>
      <label className="selectRun sessionPicker">
        <select
          aria-label="Run"
          title={
            runs.find((r) => r.id === id)
              ? display(runs.find((r) => r.id === id)!)
              : "Choose session"
          }
          value={id}
          onChange={(e) => {
            const v = e.target.value;
            if (v === "browse") {
              find("");
              rename("");
              show(true);
              dialog.current?.showModal();
            } else location.assign(href(v));
          }}
        >
          {!id && <option value="">No sessions yet</option>}
          {recent.map((r) => (
            <option key={r.id} value={r.id}>
              {display(r)}
            </option>
          ))}
          {!!runs.length && (
            <option value="browse">
              All sessions{readonly ? "" : " & rename"}…
            </option>
          )}
        </select>
        <ChevronDown size={15} />
      </label>
      <dialog
        className="sessionDialog"
        ref={dialog}
        aria-label="Session history"
        onClose={() => show(false)}
      >
        <div className="row">
          <h2>Session history</h2>
          <button
            aria-label="Close history"
            onClick={() => dialog.current?.close()}
          >
            <X size={18} />
          </button>
        </div>
        <p>
          Each session keeps its own goals and decisions. Opening one won’t
          restart it.{!readonly && " Names are saved in this browser."}
        </p>
        <input
          type="search"
          aria-label="Find a session"
          placeholder="Search by name, date or status…"
          value={filter}
          onChange={(e) => find(e.target.value)}
        />
        {!results.length && <p>No matches. Try a different name or date.</p>}
        {open &&
          results.map((r) => (
            <div className="sessionLine" key={r.id}>
              {edit === r.id ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (nameSession(r.id, value)) {
                      rename("");
                      find("");
                    } else warn("Allow browser storage to save this name.");
                  }}
                >
                  <input
                    autoFocus
                    aria-label="Session name"
                    placeholder={titles[r.id] || "Session name"}
                    maxLength={44}
                    value={value}
                    onChange={(e) => set(e.target.value)}
                  />
                  <button className="primary">Save</button>
                  <button type="button" onClick={() => rename("")}>
                    Cancel
                  </button>
                  {error && <p role="alert">{error}</p>}
                </form>
              ) : (
                <>
                  <a
                    href={href(r.id)}
                    aria-current={r.id === id ? "page" : undefined}
                  >
                    <b>
                      {label(r)} {r.id === id ? "· Current" : ""}
                    </b>
                    <small>
                      {date(r)} · {r.status === "live" ? "Running" : "Paused"} ·{" "}
                      {policies[r.mode || ""]}
                    </small>
                  </a>
                  {!readonly && !r.namespace?.startsWith("judge-") && (
                    <button
                      onClick={() => {
                        rename(r.id);
                        set(nickname(r.id));
                        warn("");
                      }}
                    >
                      Rename
                    </button>
                  )}
                </>
              )}
            </div>
          ))}
      </dialog>
    </>
  );
}

export function ExportRecord({ data }: { data: unknown }) {
  return (
    <button
      className="technicalExport"
      onClick={() => {
        const url = URL.createObjectURL(
          new Blob([JSON.stringify(data, null, 2)], {
            type: "application/json",
          }),
        );
        const a = document.createElement("a");
        a.href = url;
        a.download = "nexora-record.json";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 3000);
      }}
    >
      <Download size={14} /> Download technical record
    </button>
  );
}
export function Outcome({ flow }: { flow: any }) {
  const retail = flow.plan.metric === "shortage",
    unit = retail ? "items" : "jobs per tick";
  return (
    <div className="ownerFacts">
      <h3>What was the goal?</h3>
      <p>
        Keep{" "}
        {retail
          ? "the expected stock shortage"
          : "the number of extra jobs waiting"}{" "}
        at or below {flow.plan.target} {unit}. Before the decision, it was{" "}
        {flow.plan.before} {unit}.
      </p>
      {!flow.operations.length && (
        <p>
          No completed action is recorded. A prediction alone cannot confirm a
          result.
        </p>
      )}
      {flow.operations.map((op: any) => {
        const start = op.inverse
            ? flow.operations.find((o: any) => !o.inverse)?.receipt?.state
            : op.checkpoint?.before?.state,
          end = op.receipt?.state;
        const reads = (op.evidence || [])
          .map(
            (id: string) =>
              flow.evidence.find((x: any) => x?.id === id)?.reading?.metrics?.[
                flow.plan.metric
              ],
          )
          .filter(Number.isFinite);
        return (
          <div key={op.id}>
            <h3>{op.inverse ? "What was restored?" : "What changed?"}</h3>
            {!op.receipt ? (
              <p>The service has not confirmed this action.</p>
            ) : (
              <>
                {(retail
                  ? [
                      ["shelf", "Stock on shelf"],
                      ["reserve", "Reserve stock"],
                    ]
                  : [
                      ["workers", "Workers"],
                      ["arrival_rate", "New jobs per tick"],
                    ]
                ).map(
                  ([field, name]) =>
                    end?.[field] != null && (
                      <div className="fact" key={field}>
                        <span>{name}</span>
                        <b>
                          {start?.[field] ?? "—"}{" "}
                          <ArrowRight size={15} aria-label="to" /> {end[field]}
                        </b>
                      </div>
                    ),
                )}
              </>
            )}
            <h3>How was it checked?</h3>
            {reads.map((v: number, i: number) => (
              <div className="fact" key={i}>
                <span>Independent check {i + 1}</span>
                <b>
                  {v} {unit}
                </b>
              </div>
            ))}
            <p>
              {!op.receipt || reads.length < 2 || op.passed == null
                ? "There is not enough evidence to confirm this change."
                : op.passed
                  ? op.inverse
                    ? "The earlier settings were restored. The original goal was missed."
                    : "The checks confirmed the goal was met."
                  : "The change failed verification."}
            </p>
          </div>
        );
      })}
      <ExportRecord data={flow} />
    </div>
  );
}

export function PlainFacts({ data }: { data: any }) {
  const rows = Array.isArray(data) ? data : [data];
  return (
    <div className="ownerFacts">
      {!rows.length || !data ? (
        <p>No results recorded yet.</p>
      ) : (
        rows.map((x: any, i: number) => {
          const m = x.metrics || x;
          const pairs: Record<string, string> = {
            mae: "Average forecast error",
            unfilled: "Unfilled items",
            high_risk: "Customers at high risk",
            profiles: "Customers checked",
            mean_risk: "Average risk",
            available_skus: "Products available",
            products: "Recommendations",
            units: "Units",
            tp: "Correct alerts",
            fp: "False alarms",
            fn: "Missed problems",
            harmful: "Harmful cases",
            recovered: "Recovered cases",
            max_attempts: "Maximum repair attempts",
            bad_windows: "Poor results before an alert",
            cooldown_ticks: "Checks before trying again",
            tick_seconds: "Seconds between checks",
            latency_limit_ms: "Response limit in milliseconds",
            occurrences: "Times seen",
            successes: "Successful changes",
            trials: "Attempts",
          };
          return (
            <div key={i} className="factGroup">
              {x.tick != null && (
                <b>
                  Check {x.tick}{" "}
                  {x.valid != null
                    ? x.valid
                      ? "· Data received"
                      : "· Invalid data"
                    : ""}
                </b>
              )}
              {x.symptom && (
                <p>
                  {words(x.symptom)} · {words(x.state)}
                </p>
              )}
              {x.checks?.length > 0 && (
                <p>Last verification · {words(x.checks.at(-1)?.status)}</p>
              )}
              {x.strategy && (
                <p>
                  {words(x.strategy)} · {x.reward ? "Worked" : "Did not work"}
                </p>
              )}
              {x.recorded_at && (
                <small>{new Date(x.recorded_at).toLocaleString()}</small>
              )}
              {x.allowed_actions && (
                <p>
                  Allowed changes · {x.allowed_actions.map(words).join(", ")}
                </p>
              )}
              {x.latency_ms != null && (
                <div className="fact">
                  Response time <b>{Math.round(x.latency_ms)} ms</b>
                </div>
              )}
              {Object.entries(pairs).map(
                ([key, label]) =>
                  m[key] != null && (
                    <div key={key} className="fact">
                      {label}
                      <b>
                        {Array.isArray(m[key])
                          ? m[key].length
                          : typeof m[key] === "number"
                            ? key === "mean_risk"
                              ? Math.round(m[key] * 100) + "%"
                              : +m[key].toFixed(2)
                            : String(m[key])}
                      </b>
                    </div>
                  ),
              )}
            </div>
          );
        })
      )}
      {data && !!rows.length && <ExportRecord data={data} />}
    </div>
  );
}
