import { HistoryChart } from "./Pulse";
import { Outcome, ExportRecord, words, policies } from "./Owner";
import { Decisions, review } from "./Decision";
import { useEffect, useRef, useState } from "react";
import {
  Boxes,
  Server,
  ShieldCheck,
  X,
  ArrowRight,
  Workflow,
  Pause,
  Play,
  RefreshCw,
  History,
  CheckCircle2,
} from "lucide-react";
import type {
  Activate,
  Connect,
  Goal,
  Pause as Stop,
  Revision,
} from "./businessTypes";

type Props = {
  run: string;
  can: boolean;
  offline: boolean;
  paused: boolean;
  busy: boolean;
  post: (p: string, b: object) => Promise<any>;
  request: (p: string) => Promise<any>;
  snapshot: unknown;
  page: string;
};
type Alias = Connect["alias"];
const labels = { retail: "Retail sandbox", saas: "Local SaaS" };
const when = (v: string) => (v ? new Date(v).toLocaleTimeString() : "Never");
const human = words;
const units = (u: string) => (u === "jobs_per_tick" ? "jobs per tick" : u);
const move = (m: any) => (m ? human(m.tool) + " × " + m.amount : "No action");
function Drawer({
  data,
  close,
  href,
}: {
  data: any;
  close: () => void;
  href: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  const p = data.plan;
  return (
    <dialog
      ref={ref}
      onCancel={close}
      className="businessDrawer"
      aria-label="Workflow evidence"
    >
      <div className="row">
        <h2>Workflow evidence</h2>
        <button aria-label="Close evidence" onClick={close}>
          <X size={17} />
        </button>
      </div>
      <a className="drawerReview" href={href}>
        Review a decision <ArrowRight size={16} />
      </a>
      <p>{new Date(data.created).toLocaleString()}</p>
      <b className={data.state === "verified" ? "good" : "wait"}>
        {data.state}
      </b>{" "}
      · {words(data.reason)}
      <h3>
        {human(p.metric)} · {units(p.units)}
      </h3>
      <p>
        {data.state === "preview" ? "Operator preview" : "Goal deviation"} ·{" "}
        {policies[p.mode]}
      </p>
      <div className="readings">
        <div>
          Before<strong>{p.before}</strong>
        </div>
        <div>
          Target<strong>≤ {p.target}</strong>
        </div>
        <div>
          Simulated
          <strong>
            {p.options.find((o: any) => o.id === p.order[0])?.after ?? "—"}
          </strong>
        </div>
      </div>
      <Outcome flow={data} />
      <h3>Simulation and prior results</h3>
      {p.options.map((x: any) => (
        <div
          key={x.id}
          className={"choice " + (x.id === p.order[0] ? "picked" : "")}
        >
          <b>{move(x.action)}</b> · {x.after ?? "—"} {units(p.units)}
          <div>
            {words(x.reason) || "Allowed"}
            {x.action &&
              " · score " +
                x.score +
                " · " +
                x.passes +
                "/" +
                x.attempts +
                " prior passes"}
          </div>
        </div>
      ))}
      <h3>Event timeline</h3>
      {data.timeline.map((row: any) => (
        <div className="log" key={row.seq}>
          <time>{when(row.created_at)}</time>
          {words(row.kind)}
        </div>
      ))}
    </dialog>
  );
}

export default function Business({
  run,
  can,
  offline,
  paused,
  busy,
  post,
  request,
  snapshot,
  page,
}: Props) {
  const query = new URLSearchParams(
    typeof window === "undefined" ? "" : location.search,
  );
  const alias: Alias = query.get("company") === "saas" ? "saas" : "retail";
  const [board, set] = useState<any>(),
    [error, warn] = useState(""),
    [rev, refresh] = useState(0);
  const [target, edit] = useState(alias === "retail" ? 2 : 0),
    [mode, choose] = useState<Activate["mode"]>("observe");
  const [selected, pick] = useState(""),
    [fid, open] = useState(query.get("workflow") || "");
  const base = "/business";
  useEffect(() => {
    let active = true;
    async function load() {
      const root = await request(base + "?run_id=" + run);
      const c = root.connections.find((x: any) => x.alias === alias);
      const g = c?.goals.find((x: any) => x.id === selected) || c?.goals[0];
      const data: any = { ...root, c, g };
      if (c) {
        const path = base + "/connections/" + c.id;
        const [graph, samples, flows, learning, detail] = await Promise.all([
          request(path + "/graph"),
          request(path + "/snapshot"),
          request(base + "/workflows?run_id=" + run + "&connection_id=" + c.id),
          g
            ? request(base + "/learning?run_id=" + run + "&goal_id=" + g.id)
            : null,
          fid ? request(base + "/workflows/" + fid) : null,
        ]);
        Object.assign(data, {
          graph: graph.graph,
          items: samples.items,
          flows: flows.items,
          learning,
          detail: detail?.cid === c.id ? detail : null,
        });
      }
      if (active) {
        set(data);
        warn("");
      }
    }
    load().catch(() => {
      if (active)
        warn("Business data unavailable. Check the connection and retry.");
    });
    return () => {
      active = false;
    };
  }, [run, alias, snapshot, rev, selected, fid]);
  const link = (a: Alias) => "/" + page + "?run=" + run + "&company=" + a;
  function inspect(id: string) {
    const u = new URL(location.href);
    if (id) u.searchParams.set("workflow", id);
    else u.searchParams.delete("workflow");
    history.replaceState(history.state, "", u);
    open(id);
  }
  const c = board?.c,
    g = board?.g,
    graph = board?.graph,
    items = board?.items || [],
    latest = items[0]?.reading;
  const disabled = busy || offline || !can || !!error;
  const ready = c?.status === "ready";
  const path = base + "/connections/" + c?.id;
  async function submit(
    url: string,
    body: Connect | Revision | Goal | Activate | Stop,
  ) {
    const result = await post(url, body);
    refresh((x) => x + 1);
    return result;
  }
  const selector = (
    <div className="companies">
      {(["retail", "saas"] as const).map((a) => {
        const x = board?.connections.find((v: any) => v.alias === a);
        const Icon = a === "saas" ? Server : Boxes;
        return (
          <a
            href={link(a)}
            key={a}
            aria-current={alias === a ? "true" : undefined}
          >
            <Icon size={22} />
            <div>
              {labels[a]}
              <small>
                {a === "retail" ? "Retail predictions" : "Private HTTP service"}{" "}
                · {x?.paused ? "Paused" : x?.status || "Not connected"}
              </small>
            </div>
          </a>
        );
      })}
    </div>
  );
  const memory = (
    <section>
      <h2>
        <History size={20} />
        Business memory
      </h2>
      <p>
        Each independently checked attempt changes the score for comparable
        future choices.
      </p>
      {!board?.learning?.results.length && (
        <small>No measured outcomes for this goal.</small>
      )}
      {board?.learning?.hypotheses.map((h: any) => (
        <div className="choice" key={h.context}>
          {h.occurrences} comparable deviations ·{" "}
          {h.dates.split(",").map(when).join(", ")}
        </div>
      ))}
      {board?.learning?.results.map((x: any) => (
        <button className="flowRow" key={x.op} onClick={() => inspect(x.fid)}>
          <span>
            {move(x.request)} · {x.reward ? "Passed" : "Failed"}
            <small>
              {when(x.created)} · Score change {x.delta > 0 ? "+" : ""}
              {x.delta.toFixed(3)}
            </small>
          </span>
          <ArrowRight size={16} />
        </button>
      ))}
    </section>
  );
  const activeGoal = c?.goals.find((goal: any) => goal.active);
  const policy = c && (
    <section>
      <h2>
        <ShieldCheck size={20} />
        Business permissions
      </h2>
      <p>
        <b>
          {c.paused
            ? "Automation paused"
            : paused
              ? "Run paused"
              : !c.grants.length
                ? "Read only"
                : activeGoal?.expires * 1000 < Date.now()
                  ? "Grant expired"
                  : "Grant on file"}
        </b>{" "}
        · {c.grants.length ? human(c.grants[0]) : "Read only"} · 5 forward
        changes per 10 minutes, 20 per run. Reversals require a matching
        checkpoint.
      </p>
      <p>
        {alias === "retail"
          ? "Move 1–10 items from a seeded 25-item reserve. Keep at least 10 items. The original forecast is unchanged."
          : "Add 1–2 workers, up to 5 in total. Each worker serves 10 jobs per tick."}
      </p>
      {activeGoal && (
        <p>
          Approved by {activeGoal.actor} ·{" "}
          {activeGoal.expires * 1000 < Date.now() ? "expired" : "expires"}{" "}
          {new Date(activeGoal.expires * 1000).toLocaleString()}
        </p>
      )}
      {can && (
        <div className="actions">
          <button
            disabled={disabled || c.status === "blocked"}
            onClick={() =>
              submit(path + "/pause", {
                expected_revision: c.revision,
                paused: !c.paused,
              })
            }
          >
            {c.paused ? <Play size={15} /> : <Pause size={15} />}
            {c.paused ? "Resume automation" : "Pause automation"}
          </button>
          <button
            disabled={disabled || !c.grants.length}
            onClick={() =>
              confirm(
                "Revoke this connection’s access and stop authorized changes?",
              ) && submit(path + "/revoke", { expected_revision: c.revision })
            }
          >
            Revoke access
          </button>
        </div>
      )}
      {c.pending && <p role="status">Reconciliation pending</p>}
      {!!c.paused && (
        <p role="status">
          {c.pending ? "Stop requested" : "Automation paused"} · observation
          continues while the run is live.
        </p>
      )}
    </section>
  );
  return (
    <div className="business">
      {selector}
      {page === "business" && c && (
        <Decisions
          company={alias}
          request={request}
          snapshot={snapshot}
          run={run}
        />
      )}
      {page === "governance" && board && !c && (
        <section>
          <h2>No access granted</h2>
          <p>Connect this sandbox in Business to inspect its permissions.</p>
        </section>
      )}
      {error && (
        <div role="alert" className="banner">
          {error}
          <button onClick={() => refresh((x) => x + 1)}>Retry</button>
        </div>
      )}
      {board?.detail && fid && (
        <Drawer
          href={review(run, alias, fid)}
          data={board.detail}
          close={() => inspect("")}
        />
      )}
      {page === "memory" ? (
        memory
      ) : page === "governance" ? (
        policy
      ) : !board ? (
        <p>Loading connections…</p>
      ) : !c ? (
        <section>
          <h2>Connect {labels[alias]}</h2>
          <p>
            Read only until you approve a goal. This sandbox stays on your
            computer.
          </p>
          {can ? (
            <button
              className="primary"
              disabled={disabled}
              onClick={() =>
                submit(base + "/connections", { run_id: run, alias })
              }
            >
              Connect read only
            </button>
          ) : (
            <p>Operator access required.</p>
          )}
        </section>
      ) : (
        <>
          <section className="row connection">
            <div>
              <b>{labels[alias]}</b>
              <small>
                {c.status} · Last contact {when(c.contact)} ·{" "}
                {c.grants.length ? human(c.grants[0]) : "Read only"}
              </small>
            </div>
            {can && (
              <button
                disabled={
                  disabled ||
                  paused ||
                  c.status === "discovering" ||
                  c.status === "blocked" ||
                  c.pending
                }
                onClick={() => {
                  if (
                    !g?.active ||
                    confirm("Rediscovery suspends the active goal. Continue?")
                  )
                    submit(path + "/discover", {
                      expected_revision: c.revision,
                    });
                }}
              >
                <RefreshCw size={16} />
                {c.status === "error"
                  ? "Retry discovery"
                  : ready
                    ? "Refresh catalog"
                    : "Discover resources"}
              </button>
            )}
            {c.reason && <p className="bad">{c.reason}</p>}
            {paused && (
              <p>Resume the retailer run to monitor this connection.</p>
            )}
          </section>
          <div className="grid">
            <div>
              {graph && (
                <section>
                  {graph.warnings.map((v: string) => (
                    <p key={v}>{v}</p>
                  ))}
                  {(!ready || c.reason) && (
                    <p>Current status unknown. These are saved readings.</p>
                  )}
                  <HistoryChart
                    key={c.id}
                    automation={
                      !!g?.active &&
                      !c.paused &&
                      ["adaptive", "fixed"].includes(g.mode)
                    }
                    status={
                      offline || error || !ready || c.reason
                        ? "Last recorded"
                        : paused
                          ? "Paused"
                          : "Live"
                    }
                    items={items}
                    metric={graph.suggested.metric}
                    target={g?.target}
                  />
                  <h3>
                    {alias === "retail"
                      ? "Stock behind the latest reading"
                      : "Team capacity"}
                  </h3>
                  {latest?.sku != null && (
                    <p>
                      Priority item {latest.sku} · On shelf {latest.state.shelf}{" "}
                      · Forecast {latest.state.forecast} · Reserve{" "}
                      {latest.state.reserve}
                    </p>
                  )}
                  {ready && !c.reason && latest?.downstream && (
                    <div className="choice">
                      <b>Allocated stock · SKU {latest.sku}</b>
                      <p>
                        Stock support · {latest.downstream.support[latest.sku]}{" "}
                        items after reservations
                      </p>
                      <div>
                        Recommendations ·{" "}
                        {latest.downstream.recommendations.includes(latest.sku)
                          ? "Eligible"
                          : "Excluded"}{" "}
                        · {latest.downstream.recommendations.length} eligible
                        SKUs
                      </div>
                    </div>
                  )}
                  {ready && !c.reason && latest?.state.workers != null && (
                    <p>
                      {latest.state.arrival_rate} incoming jobs per tick ·{" "}
                      {latest.state.workers} workers · capacity{" "}
                      {latest.state.workers * graph.bounds.jobs_per_worker} jobs
                      per tick
                    </p>
                  )}

                  <h3>
                    <Workflow size={18} />
                    Process dependencies
                  </h3>
                  {graph.links.map((edge: any, j: number) => (
                    <details className="linkInfo" key={j}>
                      <summary className="dependency">
                        {human(
                          graph.nodes.find((n: any) => n.id === edge.source)
                            .name,
                        )}
                        <ArrowRight size={15} />
                        {human(
                          graph.nodes.find(
                            (n: any) => n.id === edge.destination,
                          ).name,
                        )}
                        <small>{edge.provenance}</small>
                      </summary>
                      <p>
                        Source · {edge.source}
                        <br />
                        Destination · {edge.destination}
                      </p>
                    </details>
                  ))}
                  <details>
                    <summary>What is being monitored?</summary>
                    <p>
                      {alias === "retail"
                        ? "We compare expected demand with stock on the shelf. Reserve stock can cover a shortage."
                        : "We compare incoming work with what the team can process each cycle. Zero growth means the queue has stopped growing."}
                    </p>
                    <ExportRecord data={{ graph, latest }} />
                  </details>
                </section>
              )}
              <section>
                <h2>Workflow history</h2>
                {!board.flows.length && (
                  <p>Waiting for a preview or two consecutive breaches.</p>
                )}
                {board.flows.map((f: any) => (
                  <button
                    key={f.id}
                    className="flowRow"
                    onClick={() => inspect(f.id)}
                  >
                    <span>
                      {f.state} · {when(f.created)}
                      <small>{words(f.reason)}</small>
                    </span>
                    <ArrowRight size={16} />
                  </button>
                ))}
                <a href={"/incidents?run=" + run}>Retail incident history</a>
              </section>
            </div>
            <div>
              {ready && (
                <section>
                  <h2>Business goal</h2>
                  <p>
                    {alias === "retail"
                      ? "How many items can you afford to be short?"
                      : "How much can the queue grow each cycle? Choose zero to keep up with incoming work."}
                  </p>
                  <div className="setupTrack">
                    {["Discover", "Set goal", "Activate"].map((label, i) => (
                      <span
                        key={label}
                        className={
                          i === (g?.active ? 2 : g ? 1 : 0) ? "here" : ""
                        }
                      >
                        {label}
                      </span>
                    ))}
                  </div>
                  <p>
                    Proposed · {human(graph.suggested.metric)} ≤{" "}
                    {graph.suggested.target} {units(graph.units)}
                  </p>
                  {can && (
                    <form
                      className="probe"
                      onSubmit={async (e) => {
                        e.preventDefault();
                        const result = await submit(base + "/goals", {
                          connection_id: c.id,
                          metric: graph.suggested.metric,
                          direction: "at_most",
                          target,
                          priority: 1,
                        });
                        if (result) pick(result.id);
                      }}
                    >
                      <label>
                        Target in {units(graph.units)} (0–10,000)
                        <input
                          value={target}
                          type="number"
                          required
                          min={0}
                          max={10000}
                          onChange={(e) => edit(+e.target.value)}
                        />
                      </label>
                      <button disabled={disabled}>Save proposed goal</button>
                    </form>
                  )}
                  {g && (
                    <>
                      <select
                        aria-label="Saved goal"
                        value={g.id}
                        onChange={(e) => pick(e.target.value)}
                      >
                        {c.goals.map((v: any) => (
                          <option key={v.id} value={v.id}>
                            {v.active ? "Active · " + v.mode : "Proposed"} · ≤{" "}
                            {v.target} {units(v.units)} · Goal{" "}
                            {c.goals.length - c.goals.indexOf(v)}
                          </option>
                        ))}
                      </select>
                      <p>
                        {g.active ? "Active" : "Proposed"} · target ≤ {g.target}{" "}
                        {units(g.units)}
                      </p>
                      {can && (
                        <>
                          <button
                            disabled={disabled || !!c.reason}
                            onClick={async () => {
                              const result = await submit(
                                base + "/goals/" + g.id + "/preview",
                                { expected_revision: g.revision },
                              );
                              if (result) inspect(result.id);
                            }}
                          >
                            Preview workflow
                          </button>
                          <form
                            className="probe"
                            onSubmit={(e) => {
                              e.preventDefault();
                              const writes =
                                mode === "adaptive" || mode === "fixed";
                              if (
                                confirm(
                                  (writes
                                    ? "Grant " +
                                      human(graph.capabilities[0]) +
                                      " within the displayed limits"
                                    : "Allow monitoring only") +
                                    " for one hour at target ≤ " +
                                    g.target +
                                    " " +
                                    units(g.units) +
                                    "? This replaces any active goal.",
                                )
                              )
                                submit(base + "/goals/" + g.id + "/activate", {
                                  expected_revision: g.revision,
                                  mode,
                                  policy_version: board.policy,
                                });
                            }}
                          >
                            <label>
                              Mode
                              <select
                                aria-label="Automation mode"
                                value={mode}
                                onChange={(e) =>
                                  choose(e.target.value as Activate["mode"])
                                }
                              >
                                <option value="observe">Monitor only</option>
                                <option value="preview">Preview</option>
                                <option value="fixed">Fixed sandbox</option>
                                <option value="adaptive">
                                  Autonomous sandbox
                                </option>
                              </select>
                            </label>
                            <small>
                              Review permissions below before activation. The
                              worker runs with the browser closed.
                            </small>
                            <button
                              className="primary"
                              disabled={
                                disabled ||
                                paused ||
                                !!c.paused ||
                                !!c.reason ||
                                c.pending
                              }
                            >
                              <CheckCircle2 size={16} />
                              Activate goal
                            </button>
                          </form>
                        </>
                      )}
                    </>
                  )}
                </section>
              )}
              {policy}
              {memory}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
