import { Pulse, HistoryChart, type Sample, Ranking, Results } from "../Pulse";
import { Sessions, PlainFacts, words, policies, nameSession } from "../Owner";
import { Decisions, Presentation } from "../Decision";
import { Learning, Release } from "../Release";
const hosted = process.env.NEXT_PUBLIC_JUDGE_DEMO === "1";
const guide: Record<string, string> = {
  "": "Nexora monitors goals, takes approved actions and checks the results.",
  fleet:
    "Inspect model health and downstream dependencies before testing a prediction.",
  incidents:
    "Follow a detected problem from the first alert to the last independent check.",
  business:
    "Choose a business, set a measurable goal and review the effect of each change.",
  memory: "See which actions passed verification and how their scores changed.",
  lab: "Test recovery under a controlled failure in the sandbox.",
  benchmarks: "Compare policies on identical synthetic workloads.",
  governance:
    "Review permissions, stop automation or respond to a pending request.",
};
const consequences: Record<string, string> = {
  forecast_bias:
    "Skews demand predictions. Inventory allocations and recommendations may change.",
  malformed:
    "Supplies invalid output to test how dependent services handle a bad forecast.",
  timeout: "Simulates a forecast that misses its response deadline.",
  benign_shift:
    "Changes demand within the test scenario. Watch for unnecessary interventions.",
};
function feeds(graph: any, id: string) {
  const items = graph.edges
    .filter((x: any) => x.upstream === id)
    .map((x: any) => names[x.downstream]);
  return items.length ? "Feeds " + items.join(", ") : "No downstream models";
}
import { useEffect, useState, useRef } from "react";
import { Query, Integrations, type Extensions } from "../Extensions";
import { Mark, Trend, FleetHealth, health } from "../Overview";
import {
  Menu,
  X,
  LayoutDashboard,
  Store,
  PanelLeft,
  ChevronDown,
  ChevronsUpDown,
  UserRound,
  Cpu,
  ArrowRight,
  Clock3,
  ShieldCheck as Safe,
  ListChecks,
  Workflow,
} from "lucide-react";
import Head from "next/head";
import {
  Activity,
  Boxes,
  FlaskConical,
  ShieldCheck,
  History,
  ChartNoAxesColumn,
  ArrowUpRight,
  Package,
  Shield,
  ShoppingBag,
  Plus,
  RotateCcw,
  Pause,
  Play,
  CheckCircle2,
  TriangleAlert,
  Headphones,
  UserRoundMinus,
} from "lucide-react";
type Mode = "adaptive" | "fixed" | "observe";
type Run = {
  namespace?: string;
  id: string;
  seed: number;
  mode: Mode;
  status: string;
  revision: number;
  last_tick: number;
  review: number;
  extensions: Extensions;
  graph_revision: number;
};
export type Observation = {
  id: string;
  model_id: string;
  tick: number;
  valid: boolean;
  latency_ms: number;
  metrics: Record<string, any>;
};
export type Model = {
  id: string;
  version: string;
  revision: number;
  kind: string;
  latest?: Observation;
  versions: { version: string; calibration_mae: number }[];
  capabilities: string[];
};
type Snapshot = {
  run: Run;
  models: Model[];
  series: Observation[];
  obs: Observation[];
  graph: any;
  inc: any;
  list: any[];
  memory: any;
  policy: any;
};
import { BriefcaseBusiness } from "lucide-react";
import Business from "../Business";
const navigation = [
  ["", "Overview", LayoutDashboard],
  ["business", "Business", BriefcaseBusiness],
  ["fleet", "Model fleet", Boxes],
  ["incidents", "Incidents", Activity],
  ["memory", "Memory", History],

  ["lab", "Fault lab", FlaskConical],
  ["benchmarks", "Benchmarks", ChartNoAxesColumn],
  ["governance", "Governance", ShieldCheck],
] as const;
const names: Record<string, string> = {
  demand: "Demand forecast",
  inventory: "Inventory",
  recommend: "Recommendations",
  fraud: "Fraud scoring",
  churn: "Customer churn",
  support: "Stock support",
};
const icons: Record<string, typeof Activity> = {
  demand: Activity,
  inventory: Package,
  recommend: ShoppingBag,
  fraud: Shield,
  churn: UserRoundMinus,
  support: Headphones,
};
const fmt = (x?: number, d = 2) => (x == null ? "—" : x.toFixed(d));
const human = words;

const time = (s: string) => new Date(s).toLocaleTimeString("en-GB");
const api = "/api/v1";
async function request(path: string, body?: object) {
  const res = await fetch(api + path, {
    cache: "no-store",
    method: body ? "POST" : "GET",
    headers: {
      "X-Nexora": "1",
      ...(body
        ? {
            "Content-Type": "application/json",
            "Idempotency-Key": crypto.randomUUID(),
          }
        : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(15000),
  });
  if (!res.ok)
    throw Error((await res.json()).error?.message || "Service unavailable");
  return res.json();
}
function Evidence({
  data,
  title = "Inspect records",
}: {
  data: any;
  title?: string;
}) {
  return (
    <details>
      <summary>{title}</summary>
      <PlainFacts data={data} />
    </details>
  );
}
function Trace({ i, full = false }: { i: any; full?: boolean }) {
  if (!i)
    return (
      <section className="incident">
        <h2>Incident evidence</h2>
        <div className="empty">
          <span className="safe">
            <Safe size={36} />
          </span>
          <h3>No incidents detected</h3>A controlled test in the Fault lab will
          show how the agents respond.
        </div>
      </section>
    );
  return (
    <section className="incident">
      <div className="row">
        <small>Incident review</small>
        <b
          className={
            i.state === "resolved"
              ? "good"
              : i.state === "escalated"
                ? "bad"
                : "wait"
          }
        >
          {human(i.state)}
        </b>
      </div>
      <h2>
        {names[i.node]} · {human(i.symptom)}
      </h2>
      <p>
        Detected at tick {i.tick} ·{" "}
        {i.evidence.affected.map((x: string) => names[x]).join(" → ")}
      </p>
      <div className="trackSummary">
        <div>
          <small>Detected</small>
          <b>{human(i.symptom)}</b>
        </div>
        <div>
          <small>Last selection</small>
          <b>{human(i.decisions.at(-1)?.selected) || "No strategy selected"}</b>
        </div>
        <div>
          <small>Last check</small>
          <b>{i.checks.at(-1)?.status || "No check yet"}</b>
        </div>
      </div>
      <div className="readings">
        <div>
          Baseline error<strong>{fmt(i.evidence.baseline)}</strong>
        </div>
        <div>
          At detection
          <strong>
            {fmt(
              i.observations.find((x: Observation) => x.model_id === "demand")
                ?.metrics.mae,
            )}
          </strong>
        </div>
        <div>
          Unfilled units
          <strong>
            {i.observations.find((x: Observation) => x.model_id === "inventory")
              ?.metrics.unfilled ?? "—"}
          </strong>
        </div>
      </div>
      {i.decisions.map((d: any) => (
        <div key={d.id}>
          <h3>
            <ListChecks size={17} />
            Shadow comparison
          </h3>
          <p>{d.reason}</p>
          {i.timeline
            .filter((m: any) => m.envelope.payload.recommendation)
            .map((m: any) => (
              <p key={m.id}>
                Gemini suggestion · {m.envelope.payload.recommendation.summary}
              </p>
            ))}
          {d.candidates.map((c: any) => (
            <div
              key={c.strategy}
              className={
                "choice " + (d.selected === c.strategy ? "picked" : "")
              }
            >
              <div className="row">
                <b>{human(c.strategy)}</b>
                <span>
                  {!c.eligible
                    ? "Vetoed"
                    : c.strategy === d.selected
                      ? "Selected"
                      : "Available"}
                </span>
              </div>
              <div>
                MAE {fmt(c.estimate.mae)} · {c.estimate.unfilled ?? "—"}{" "}
                unfilled · {c.cost_ms} ms est.
              </div>
              {c.score != null && (
                <div>
                  {c.successes}/{c.trials} prior wins · score {fmt(c.score, 3)}
                </div>
              )}
              {!c.eligible && <div>{c.reason}</div>}
            </div>
          ))}
        </div>
      ))}
      {i.checks.length > 0 && (
        <h3>
          <Safe size={17} />
          Independent verification
        </h3>
      )}
      {i.checks.map(({ id, metrics: m, status }: any) => (
        <div className="check" key={id}>
          <b className={status === "pass" ? "good" : "bad"}>{status}</b>{" "}
          {m.restore ? "Restoration" : "Repair"} · batch {m.batch}
          {Number.isFinite(m.old.mae) && Number.isFinite(m.new.mae) && (
            <Ranking
              title="Average forecast error · lower is better"
              unit=" items"
              entries={[
                {
                  name: "Before",
                  value: m.old.mae,
                  note: "Original forecast compared with actual demand.",
                },
                {
                  name: "After",
                  value: m.new.mae,
                  note:
                    "The new forecast was checked against the same demand. The limit is " +
                    fmt(m.limit) +
                    " items.",
                },
              ]}
            />
          )}
          <p>
            MAE {fmt(m.old.mae)} → {fmt(m.new.mae)} · limit {fmt(m.limit)}
            <br />
            Unfilled {m.old.unfilled ?? "—"} → {m.new.unfilled ?? "—"} ·{" "}
            {m.new.units ?? "—"}/1,200 units
          </p>
        </div>
      ))}
      <h3>
        <Activity size={17} />
        Agent timeline
      </h3>
      {i.timeline.map((m: any) => (
        <div className="log" key={m.id}>
          <time>{time(m.created_at)}</time>
          <div>
            <b>{m.sender}</b> → {m.recipient}
            <div>
              {human(m.kind)} {m.envelope.payload.reason}{" "}
              {m.envelope.payload.after &&
                " · updated score " + fmt(m.envelope.payload.after.score, 3)}
            </div>
          </div>
        </div>
      ))}
      {full ? (
        <Evidence data={i} title="Observations, checkpoints and decisions" />
      ) : (
        <a href={"/incidents/" + i.id + "?run=" + i.run_id}>
          Full evidence <ArrowUpRight size={15} />
        </a>
      )}
    </section>
  );
}
function Bench({ can, post }: { can: boolean; post: Function }) {
  const [report, set] = useState<any>(),
    [id, choose] = useState(""),
    [err, error] = useState("");
  useEffect(() => {
    let active = true;
    const load = () =>
      request("/benchmarks" + (id ? "/" + id : ""))
        .then((x) => {
          if (active) {
            set(id ? x : x.items[0]);
            error("");
          }
        })
        .catch((e) => error(e.message));
    load();
    const h = setInterval(load, 5000);
    return () => {
      active = false;
      clearInterval(h);
    };
  }, [id]);
  return (
    <section>
      <h2>
        <ChartNoAxesColumn size={21} />
        Paired trials
      </h2>
      <p>
        Compare the same synthetic workloads across three policies. Time is
        measured in ticks.
      </p>
      {can && (
        <button
          className="primary"
          onClick={async () => {
            const x = await post("/benchmarks", {
              seeds: [42, 43, 44],
              modes: ["observe", "fixed", "adaptive"],
            });
            if (x) choose(x.id);
          }}
        >
          Run smoke comparison
        </button>
      )}{" "}
      {err}
      {!report ? (
        <p>No exports available.</p>
      ) : (
        <>
          <h3>Comparison · {human(report.status)}</h3>
          {report.summary && (
            <>
              <Results summary={report.summary} />
              {Object.entries(report.summary).map(([mode, s]: any) => (
                <div key={mode} className="choice">
                  <h3>{policies[mode] || mode}</h3>
                  {s.recovered}/{s.harmful} verified · {s.tp} matched alerts ·{" "}
                  {s.fp} false alarms · {s.fn} missed
                  <Evidence data={s} />
                </div>
              ))}
              <a href={api + "/benchmarks/" + report.id + "/rows"}>
                Download trial CSV
              </a>
            </>
          )}
        </>
      )}
    </section>
  );
}
type Example = { id: string; before: number; after: number };
type BusinessExample = Example & { samples: Sample[]; target: number };
type Tour = { run: string; retail: BusinessExample; saas: BusinessExample; repair: Example };

function JudgeTour({ tour }: { tour: Tour }) {
  const cases = [
    ["retail", "Retail", "Projected shortage", "items"],
    ["saas", "SaaS", "Queue growth", "jobs per cycle"],
    ["repair", "Model recovery", "Forecast error", "items"],
  ] as const;
  return (
    <section className="judgeTour">
      <div className="row">
        <h2>Explore three decisions</h2>
        <small>Recorded sandbox evidence · Select a result for the full story</small>
      </div>
      <div className="tourCases">
        {cases.map(([key, title, label, units]) => {
          const result = tour[key];
          const format = (value: number) => key === "repair" ? value.toFixed(2) : value;
          return (
            <a key={key} href={key === "repair"
              ? "/incidents/" + result.id + "?run=" + tour.run
              : "/present?run=" + tour.run + "&company=" + key + "&workflow=" + result.id}>
              <span>{title}<ArrowUpRight size={17} /></span>
              <strong>{format(result.before)} → <em>{format(result.after)}</em></strong>
              <small>{label} · {units}</small>
            </a>
          );
        })}
      </div>
    </section>
  );
}

export default function Home() {
  const [tour, setTour] = useState<Tour>();
  const [chart, chooseChart] = useState<"retail" | "saas" | "current">("retail");
  const [business, showBusiness] = useState(false);
  const nav = navigation.filter((x) => business || x[0] !== "business");
  const [view, V] = useState(""),
    [id, I] = useState(""),
    [runs, R] = useState<Run[]>([]),
    [snap, S] = useState<Snapshot>(),
    [role, A] = useState(""),
    [ready, H] = useState<any>(),
    [offline, O] = useState(true),
    [notice, N] = useState(""),
    [busy, B] = useState(false),
    [node, D] = useState("demand"),
    [mode, M] = useState<Mode>("adaptive"),
    [seed, F] = useState(42),
    [review, W] = useState(false),
    [kind, K] = useState("forecast_bias"),
    [ticks, T] = useState(12),
    [create, C] = useState(false);
  useEffect(() => {
    if (id && !new URLSearchParams(location.search).has("run")) {
      const current = new URL(location.href);
      current.searchParams.set("run", id);
      window.history.replaceState(window.history.state, "", current);
    }
  }, [id]);
  const [revision, bump] = useState(0);
  const [lost, lostAt] = useState("Connecting");
  const demoDialog = useRef<HTMLDialogElement>(null);
  const [sessionName, setName] = useState("");
  const [menu, setMenu] = useState(false);
  const menuToggle = useRef<HTMLButtonElement>(null);
  const [compact, collapse] = useState(false);
  const refresh = useRef<() => void>(() => {});
  useEffect(() => {
    V(location.pathname.split("/")[1]);
    const role = hosted ? "operator" : sessionStorage.getItem("role") || "operator";
    request("/session?role=" + role)
      .then((x) => {
        A(x.role);
        return Promise.all([
          request("/features").catch(() => ({ business: false })),
          request("/runs?compact=true"),
        ]).then(([features, rows]) => {
          showBusiness(features.business);
          if (hosted) {
            setTour(features.showcase);
            const requested = new URLSearchParams(location.search).get("run");
            if (requested && requested !== features.showcase?.run &&
                !rows.items.some((r: Run) => r.id === requested)) {
              location.replace("/");
              return { items: [] };
            }
          }
          return rows;
        });
      })
      .then((x) => {
        R(x.items);
        I(
          new URLSearchParams(location.search).get("run") ||
            (hosted && x.items.find((r: Run) => r.namespace?.startsWith("judge-"))?.id) ||
            x.items.find((r: Run) => !r.namespace?.startsWith("judge-"))?.id ||
            x.items[0]?.id ||
            "",
        );
        O(false);
      })
      .catch((e) => N(e.message));
  }, []);
  useEffect(() => {
    if (!role) return;
    let active = true,
      loading = false,
      again = false,
      seq = Number(sessionStorage.getItem(id) || 0);
    const path = "/runs/" + id;
    async function load() {
      if (loading) {
        again = true;
        return;
      }
      loading = true;
      try {
        const h = await request("/ready");
        if (!active) return;
        H(h);
        const page = location.pathname.split("/")[1];
        if (id && page !== "present") {
          const [run, models, obs, graph, list, memory, policy, series] =
            await Promise.all(
              [
                "",
                ["", "fleet", "lab"].includes(page) ? "/models" : null,
                page === "" ? "/observations" : null,
                ["", "fleet", "lab"].includes(page) ? "/graph" : null,
                "/incidents",
                page === "memory" ? "/memory" : null,
                page === "governance" ? "/policy" : null,
                ...(location.pathname === "/"
                  ? ["/observations?model_id=demand"]
                  : []),
              ].map((p) => (p === null ? { items: [] } : request(path + p))),
            );
          const iid = location.pathname.split("/")[2] || list.items[0]?.id;
          const inc = iid ? await request(path + "/incidents/" + iid) : null;
          if (active)
            S({
              run,
              series: series?.items || [],
              models: models.items,
              obs: obs.items,
              graph,
              list: list.items,
              memory,
              policy,
              inc,
            });
        }
        if (active && page === "present") bump((v) => v + 1);
        if (active) O(false);
      } catch {
        if (active) O(true);
      } finally {
        loading = false;
        if (again && active) {
          again = false;
          load();
        }
      }
    }
    refresh.current = load;
    load();
    const interval = setInterval(load, 6500);
    const stream = id
      ? new EventSource(
          api + path + "/events?after=" + (sessionStorage.getItem(id) || 0),
        )
      : null;
    if (stream) {
      stream.onerror = () => {
        O(true);
        lostAt((x) =>
          x.startsWith("Disconnected")
            ? x
            : "Disconnected since " + new Date().toLocaleTimeString(),
        );
      };
      stream.onopen = () => {
        lostAt("");
        load();
      };
      for (const name of [
        "observation.saved",
        "incident.changed",
        "decision.created",
        "action.finished",
        "verification.finished",
        "learning.updated",
        "run.changed",
        "snapshot.required",
        "business.changed",
        "business.discovered",
        "goal.breached",
        "workflow.proposed",
        "workflow.changed",
        "workflow.denied",
        "workflow.applied",
        "workflow.verified",
        "workflow.compensated",
        "workflow.escalated",
        "business.learned",
      ])
        stream.addEventListener(name, (ev) => {
          const n = Number((ev as MessageEvent).lastEventId);
          if (n > seq) {
            seq = n;
            sessionStorage.setItem(id, String(n));
            if (
              location.pathname !== "/present" ||
              name !== "observation.saved"
            )
              load();
          }
        });
    }
    return () => {
      active = false;
      clearInterval(interval);
      stream?.close();
    };
  }, [id, role]);
  const run = snap?.run,
    can = role === "operator",
    url = (v: string) => "/" + v + (id ? "?run=" + id : "");
  const paused = run?.status === "paused";
  const demo = runs.find((x) => x.namespace?.startsWith("judge-"));
  const isDemo = run?.namespace?.startsWith("judge-");
  const previousDemo = isDemo && demo?.id !== id;
  const prior = demo?.id === id ? run : demo;
  const returnRun = isDemo
    ? runs.find(
        (r) =>
          r.id === sessionStorage.getItem("judgeReturn") &&
          !r.namespace?.startsWith("judge-"),
      )
    : undefined;

  async function post(path: string, body: object) {
    if (busy) return;
    B(true);
    N("");
    try {
      const x = await request(path, body);
      refresh.current();
      return x;
    } catch (e: any) {
      N(e.message);
    } finally {
      B(false);
    }
  }
  const i = snap?.inc,
    model = snap?.models.find((x) => x.id === node),
    demand = snap?.models.find((x) => x.id === "demand");
  const baseline =
    demand?.versions.find((x) => x.version === demand.version)
      ?.calibration_mae || 0;
  const limit = Math.max(2, baseline * 1.5);
  const affected: string[] = i && !i.closed_at ? i.evidence.affected : [];
  const live =
    offline || lost.startsWith("Disconnected")
      ? "Disconnected"
      : paused
        ? "Paused"
        : run
          ? "Live"
          : "Ready";
  if (view === "present")
    return (
      <>
        <Head>
          <link rel="icon" href="data:," />
          <title>Judge presentation · Nexora</title>
        </Head>
        <a className="skip" href="#workspace">
          Skip to content
        </a>
        <Presentation
          runs={runs}
          run={id}
          request={request}
          snapshot={revision}
          disconnected={lost || (offline ? "Data unavailable" : "")}
          notice={notice}
          available={business}
        />
      </>
    );
  return (
    <>
      <Head>
        <link rel="icon" href="data:," />
        <title>
          {(nav.find((x) => x[0] === view)?.[1] || "Overview") + " · Nexora"}
        </title>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>
      <a className="skip" href="#workspace">
        Skip to content
      </a>
      <div
        className={compact ? "shell compact" : "shell"}
        data-view={view || "overview"}
      >
        <aside
          onKeyDown={(e) => {
            if (e.key === "Escape" && menu) {
              setMenu(false);
              menuToggle.current?.focus();
            }
          }}
        >
          <div className="brand">
            <button
              className="menuButton"
              ref={menuToggle}
              aria-label={menu ? "Close navigation" : "Open navigation"}
              aria-controls="pages"
              aria-expanded={menu}
              onClick={() => setMenu(!menu)}
            >
              {menu ? <X size={21} /> : <Menu size={21} />}
            </button>
            <Mark />
            <span>Nexora</span>
          </div>
          <nav id="pages" className={menu ? "open" : ""}>
            {nav.map(([v, label, Icon], j) => (
              <div key={v}>
                {(j === 0 || v === "lab") && (
                  <small>{j === 0 ? "Workspace" : "Tools"}</small>
                )}
                <a
                  aria-current={v === view ? "page" : undefined}
                  title={label}
                  aria-label={label}
                  className={v === view ? "active" : ""}
                  href={url(v)}
                >
                  <Icon size={19} />
                  <span>{label}</span>
                  {v === "incidents" && affected.length > 0 && <i />}
                </a>
              </div>
            ))}
          </nav>
          <div className="foot">
            <div className="environment">
              <Cpu size={18} />
              <div>
                {hosted ? "Shared demo" : "Local sandbox"}
                <small>
                  {run?.extensions?.provider.enabled && run.mode === "adaptive"
                    ? "Gemini enabled"
                    : "Rules planner"}
                </small>
              </div>
            </div>
            <label className="profile">
              <i>
                <UserRound size={19} />
              </i>
              <span>
                {role || "Account"}
                <small>{hosted ? "Judge access" : "Local role"}</small>
              </span>
              {!hosted && <><ChevronsUpDown size={16} />
              <select
                aria-label="Local role"
                value={role}
                onChange={(ev) => {
                  sessionStorage.setItem("role", ev.target.value);
                  location.reload();
                }}
              >
                {["operator", "viewer", "reviewer"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select></>}
            </label>
          </div>
        </aside>
        <main>
          <header>
            <button
              className="iconButton"
              aria-label={compact ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!compact}
              onClick={() => collapse(!compact)}
            >
              <PanelLeft size={19} />
            </button>
            <span className="badge">
              <Store size={17} /> {hosted ? "Shared demo" : "Local sandbox"}
            </span>
            <span className="slash">/</span>
            <Sessions
              runs={runs}
              id={id}
              request={request}
              enabled={business}
              readonly={!can}
              href={(next) => "/" + view + "?run=" + next}
            />
            <span
              className={
                "status " + (offline ? "bad" : paused ? "wait" : "good")
              }
            >
              <i />
              {role ? live : "Connecting"}
            </span>
            <small className="beat" title="Last worker heartbeat">
              <Clock3 size={14} />
              {ready && time(new Date(ready.heartbeat * 1000).toISOString())}
            </small>
            {can && (
              <button aria-expanded={create || !id} onClick={() => C(!create)}>
                <Plus size={17} />
                New run
              </button>
            )}
          </header>
          <article id="workspace" tabIndex={-1}>
            <div className="row title">
              <div>
                <h1>{nav.find((x) => x[0] === view)?.[1] || "Overview"}</h1>
                <p className="pageGuide">{guide[view]}</p>
                {run && (
                  <div className="subtitle">
                    <span>{policies[run.mode]}</span>
                    <i />
                    {run.last_tick} monitoring cycles
                  </div>
                )}
              </div>
              {can && run && (
                <div className="actions">
                  {business && (view === "" || view === "business") && (
                    <>
                      <button
                        className="resetDemo"
                        disabled={busy || offline}
                        onClick={() => demoDialog.current?.showModal()}
                      >
                        <RotateCcw size={16} />
                        Reset demo
                      </button>
                      <dialog
                        ref={demoDialog}
                        className="sessionDialog demoDialog"
                        aria-labelledby="demoTitle"
                        onCancel={(e) => {
                          if (busy) e.preventDefault();
                        }}
                      >
                        <h2 id="demoTitle">
                          <RotateCcw size={22} />
                          Reset the judge demo?
                        </h2>
                        <p>
                          Start from the same sample data with fresh stock, two
                          service workers and no previous decisions or learned
                          preferences.
                        </p>
                        <p>
                          {demo
                            ? "This pauses the shared judge demo for everyone using it. Its history stays saved. "
                            : ""}
                          Your other sessions, recorded decisions and benchmarks
                          stay unchanged.
                        </p>
                        <p>
                          Both businesses start in read-only mode. You choose
                          whether to allow changes.
                        </p>
                        <div className="actions">
                          <button
                            autoFocus
                            disabled={busy}
                            onClick={() => demoDialog.current?.close()}
                          >
                            Cancel
                          </button>
                          <button
                            className="primary"
                            disabled={busy || offline}
                            onClick={async () => {
                              const result = await post(
                                "/business/demo/reset",
                                {
                                  previous: prior?.id ?? null,
                                  revision: prior?.revision ?? null,
                                },
                              );
                              demoDialog.current?.close();
                              if (result) {
                                if (!isDemo)
                                  sessionStorage.setItem("judgeReturn", id);
                                location.replace("/?run=" + result.id);
                              }
                            }}
                          >
                            {busy ? "Preparing demo…" : "Start fresh"}
                          </button>
                        </div>
                      </dialog>
                    </>
                  )}
                  <button
                    disabled={busy || offline || !!previousDemo}
                    onClick={() =>
                      post("/runs/" + id + "/pause", {
                        paused: !paused,
                        expected_revision: run.revision,
                      })
                    }
                  >
                    {paused ? <Play size={15} /> : <Pause size={15} />}
                    {paused ? "Resume" : "Pause"}
                  </button>
                  {(view === "incidents" || view === "") && (
                    <a
                      href={url("lab")}
                      className={view === "incidents" ? "primary" : "labLink"}
                    >
                      <FlaskConical size={17} />
                      Inject fault
                    </a>
                  )}
                </div>
              )}
            </div>
            {isDemo && (!tour || view !== "" || previousDemo) && (
              <div className="judgeHint">
                <div>
                  <b>{previousDemo ? "Previous judge demo" : "Judge demo"}</b>
                  <span>
                    {previousDemo
                      ? "This session has ended."
                      : "Choose a business to explore a goal. Saved examples and benchmark reports stay separate."}
                  </span>
                </div>
                {previousDemo ? (
                  <a href={"/?run=" + demo?.id}>Open current demo</a>
                ) : (
                  <>
                    <a href={url("business") + "&company=retail"}>
                      Explore stock
                    </a>
                    <a href={url("business") + "&company=saas"}>
                      Explore staffing
                    </a>
                    {returnRun && (
                      <a href={"/?run=" + returnRun.id}>
                        Back to saved session
                      </a>
                    )}
                  </>
                )}
              </div>
            )}
            {!role && !notice && <p role="status">Connecting to Nexora…</p>}
            {notice && (
              <p
                role="alert"
                className={
                  notice.startsWith("Queued") ? "banner success" : "banner"
                }
              >
                {notice}{" "}
                <button onClick={() => location.reload()}>Refresh</button>
              </p>
            )}
            {(offline || lost.startsWith("Disconnected")) && role && (
              <p className="banner">
                {lost.startsWith("Disconnected") ? lost : "Data unavailable"}.
                Reconnecting to the sandbox.{" "}
                {snap
                  ? "The last snapshot may be stale."
                  : "Check the run link and connection."}
              </p>
            )}
            {can && (create || !id) && (
              <section className="start">
                <h2>
                  <Plus />
                  Start a new session
                </h2>
                <p>
                  Test a business goal with sample data. Other sessions keep
                  their history. Give this one a name you will recognize on this
                  browser.
                </p>
                <div className="actions">
                  <label>
                    Session name
                    <input
                      placeholder="Weekend stock check"
                      maxLength={44}
                      value={sessionName}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </label>
                  <label>
                    Seed{" "}
                    <input
                      type="number"
                      min={0}
                      value={seed}
                      onChange={(e) => F(+e.target.value)}
                    />
                  </label>
                  <select
                    aria-label="Policy"
                    value={mode}
                    onChange={(e) => M(e.target.value as Mode)}
                  >
                    {["adaptive", "fixed", "observe"].map((m) => (
                      <option key={m} value={m}>
                        {policies[m]}
                      </option>
                    ))}
                  </select>
                  <label>
                    <input
                      type="checkbox"
                      disabled={hosted}
                      checked={review}
                      onChange={(e) => W(e.target.checked)}
                    />{" "}
                    Require review
                  </label>
                  <small>
                    Keep the default seed to repeat the same starting
                    conditions. Require review pauses a model repair for a
                    reviewer.
                  </small>
                  <button
                    disabled={busy || seed < 0 || !Number.isInteger(seed)}
                    className="primary"
                    onClick={async () => {
                      const x = await post("/runs", { mode, seed, review });
                      if (x) {
                        if (sessionName.trim()) nameSession(x.id, sessionName);
                        location.assign("/?run=" + x.id);
                      }
                    }}
                  >
                    Start run
                  </button>
                </div>
              </section>
            )}
            {!can && !id && role && (
              <p>No runs yet. An operator can start one.</p>
            )}
            {view === "benchmarks" && role && (
              <>
                {business && <Release />}
                {!hosted && <Bench can={can} post={post} />}
              </>
            )}
            {snap && run && (
              <>
                {view === "" && (
                  <>
                    {affected.length > 0 && (
                      <a className="alertLink" href={url("incidents")}>
                        <TriangleAlert size={18} /> {names[i.node]} needs
                        attention · {human(i.symptom)} <ArrowRight size={16} />
                      </a>
                    )}
                    {tour ? <JudgeTour tour={tour} /> : business && (
                      <Decisions run={id} request={request} snapshot={snap} />
                    )}
                    {business && !tour && (
                      <details className="starter">
                        <summary>How can I use this for my business?</summary>
                        <p>
                          Start with one problem you can measure. Choose stock
                          shortages for a shop, or a growing queue of work for a
                          service team.
                        </p>
                        <ol>
                          <li>Start a new run and name it after your goal.</li>
                          <li>
                            In Business, select a sample business, connect it
                            for viewing and discover its resources.
                          </li>
                          <li>
                            Set a limit and preview the change. Choose Monitor
                            only to watch, or Autonomous sandbox to allow
                            changes within the displayed limits.
                          </li>
                          <li>
                            Open the decision and compare the two independent
                            checks with your target.
                          </li>
                        </ol>
                        <p>
                          This is a practice environment. Using your own
                          business data requires a supported connection and
                          permission rules. Nothing here changes your real stock
                          or staffing.
                        </p>
                        <a href={url("business")}>Explore Business →</a>
                      </details>
                    )}
                    {tour && (
                      <section className="pulsePanel">
                        <div className="pulseHead">
                          <h2>Business trends</h2>
                          <div className="pulseSwitch">
                            {(["retail", "saas", "current"] as const).map(k =>
                              <button key={k} aria-pressed={chart === k} onClick={() => chooseChart(k)}>
                                {{retail: "Stock replay", saas: "Service replay", current: "Current session"}[k]}
                              </button>
                            )}
                          </div>
                          {chart !== "current" && <a href={"/present?run=" + tour.run + "&company=" + chart + "&workflow=" + tour[chart].id}>Review this decision →</a>}
                        </div>
                        {chart !== "current" ? (
                          <HistoryChart key={chart} items={tour[chart].samples} target={tour[chart].target}
                            status="Replay" automation={false} metric={chart === "retail" ? "shortage" : "backlog_growth"} />
                        ) : (
                          <Pulse key={id} run={id} request={request} snapshot={snap} status={live} embedded />
                        )}
                      </section>
                    )}
                    {business && !tour && (
                      <Pulse
                        key={id}
                        run={id}
                        request={request}
                        snapshot={snap}
                        status={live}
                      />
                    )}
                    {tour && (
                      <div className="tourLinks">
                        <a href={url("business") + "&company=retail"}>Stock decisions →</a>
                        <a href={url("business") + "&company=saas"}>Service decisions →</a>
                        <a href={url("memory")}>What changed next →</a>
                        <a href={url("benchmarks")}>Compare policies →</a>
                      </div>
                    )}
                    <div className="grid metrics">
                      <Trend obs={snap.series} limit={limit} />
                      <FleetHealth
                        models={snap.models}
                        limit={limit}
                        affected={affected}
                        href={url("fleet")}
                      />
                    </div>
                    <div className="grid overview">
                      <section className="map">
                        <div className="row">
                          <h2>Dependency map</h2>
                          <small className="caption">
                            <Workflow size={16} /> {snap.graph.nodes.length}{" "}
                            models
                          </small>
                        </div>
                        <div
                          className={
                            "canvas " +
                            (run.graph_revision === 2 ? "expanded" : "")
                          }
                        >
                          {snap.graph.nodes.map(({ id: x }: any) => {
                            const item = snap.models.find((a) => a.id === x),
                              Icon = icons[x],
                              obs = item?.latest,
                              m = obs?.metrics;
                            const state = item
                              ? health(item, limit, affected)
                              : "Waiting";
                            const edge = snap.graph.edges.find(
                              (e: any) => e.downstream === x,
                            );
                            const observed =
                              edge &&
                              snap.graph.lineage.find(
                                (l: any) => l.model_id === x,
                              )?.parent_ids.length;
                            const independent = x === "fraud" || x === "churn";
                            const metric =
                              m?.error ||
                              (!obs
                                ? "Waiting"
                                : x === "demand"
                                  ? m.mae == null
                                    ? "Awaiting labels"
                                    : fmt(m.mae) + " MAE"
                                  : x === "inventory"
                                    ? m.unfilled + " unfilled"
                                    : x === "recommend"
                                      ? m.products?.length + " available"
                                      : x === "support"
                                        ? m.available_skus?.length + " in stock"
                                        : x === "churn"
                                          ? fmt(100 * m.mean_risk, 1) + "% risk"
                                          : fmt(obs.latency_ms, 1) + " ms");
                            return (
                              <div
                                key={x}
                                className={
                                  "station " +
                                  x +
                                  (independent ? " separate" : "") +
                                  (affected.includes(x) ? " affected" : "")
                                }
                              >
                                {edge && (
                                  <span
                                    className="edge"
                                    title={
                                      names[edge.upstream] + " → " + names[x]
                                    }
                                  >
                                    <ArrowRight size={16} />
                                    <span>
                                      {observed ? "Observed" : "Declared"} from{" "}
                                      {names[edge.upstream]}
                                    </span>
                                  </span>
                                )}
                                <button
                                  className="node"
                                  aria-pressed={node === x}
                                  onClick={() => D(x)}
                                  title={names[x] + " · " + state}
                                >
                                  <span className="tile">
                                    <Icon size={20} />
                                  </span>
                                  <span>
                                    <b>{names[x]}</b>
                                    <small>
                                      {item?.version} · {metric}
                                    </small>
                                  </span>
                                  {state === "Attention" ? (
                                    <TriangleAlert
                                      className="bad"
                                      size={15}
                                      aria-label="Anomaly"
                                    />
                                  ) : state === "Healthy" ? (
                                    <CheckCircle2
                                      className="good"
                                      size={15}
                                      aria-label="Valid"
                                    />
                                  ) : null}
                                </button>
                              </div>
                            );
                          })}
                          <small className="independent">
                            Independent models
                          </small>
                        </div>
                        <div className="nodeDetail" aria-live="polite">
                          <b>{names[node]}</b>
                          <span>{feeds(snap.graph, node)}</span>
                        </div>
                        <Evidence
                          title={names[node] + " · recent observations"}
                          data={snap.obs
                            .filter((x) => x.model_id === node)
                            .slice(0, 5)}
                        />
                      </section>
                      <Trace i={i} />
                    </div>
                  </>
                )}
                {business &&
                  ["business", "memory", "governance"].includes(view) && (
                    <Business
                      key={id}
                      run={id}
                      can={can}
                      offline={offline}
                      paused={paused}
                      busy={busy}
                      post={post}
                      request={request}
                      snapshot={snap}
                      page={view}
                    />
                  )}
                {view === "business" && !business && (
                  <section>
                    Business automation is unavailable on this deployment.
                  </section>
                )}
                {view === "fleet" && (
                  <>
                    <h2 className="subhead">
                      Monitored services ·{" "}
                      {
                        snap.models.filter(
                          (m) => health(m, limit, affected) === "Attention",
                        ).length
                      }{" "}
                      need attention
                    </h2>
                    <section>
                      <Ranking
                        title="Response time · shorter is faster"
                        unit=" ms"
                        entries={snap.models
                          .filter((m) => m.latest != null)
                          .map((m) => ({
                            name: names[m.id],
                            value: m.latest!.latency_ms,
                            note:
                              names[m.id] +
                              " · " +
                              health(m, limit, affected) +
                              " · " +
                              (m.latest!.valid
                                ? "Responded in "
                                : "Invalid response after ") +
                              m.latest!.latency_ms.toFixed(3) +
                              " milliseconds on check " +
                              m.latest!.tick +
                              ".",
                          }))}
                      />
                    </section>
                    <div className="cards fleetModels">
                      {[...snap.models]
                        .sort(
                          (a, b) =>
                            Number(health(b, limit, affected) === "Attention") -
                            Number(health(a, limit, affected) === "Attention"),
                        )
                        .map((m) => (
                          <section key={m.id} className={m.id}>
                            <div className="tile">
                              {(() => {
                                const Icon = icons[m.id];
                                return <Icon size={20} />;
                              })()}
                            </div>
                            <small>
                              {human(m.kind)} · revision {m.revision}
                            </small>
                            <h2>
                              {names[m.id]} {m.version}
                            </h2>
                            <p>
                              <b
                                className={
                                  health(m, limit, affected) === "Attention"
                                    ? "bad"
                                    : "modelState"
                                }
                              >
                                {health(m, limit, affected)}
                              </b>{" "}
                              {m.latest?.metrics.error} ·{" "}
                              {fmt(m.latest?.latency_ms)} ms
                            </p>
                            {m.id === "demand" && (
                              <p>
                                {m.latest?.metrics.mae == null
                                  ? "Awaiting labels"
                                  : "MAE " + fmt(m.latest.metrics.mae)}{" "}
                                ·{" "}
                                {m.versions
                                  .map(
                                    (v) =>
                                      v.version +
                                      " baseline " +
                                      fmt(v.calibration_mae),
                                  )
                                  .join(" / ")}
                              </p>
                            )}
                            {m.id === "churn" && m.latest && (
                              <p>
                                {m.latest.metrics.high_risk} of{" "}
                                {m.latest.metrics.profiles} at or above 70% risk
                                · holdout AUC {fmt(m.latest.metrics.roc_auc, 3)}
                              </p>
                            )}
                            {m.id === "support" && m.latest?.valid && (
                              <p>
                                {m.latest.metrics.available_skus.length} of 32
                                SKUs available · read-only lookup
                              </p>
                            )}
                            <p>{feeds(snap.graph, m.id)}</p>
                            <p>
                              {m.capabilities.map(human).join(" · ") ||
                                "Read only"}
                            </p>
                            <Evidence
                              data={m.latest}
                              title="Latest observation"
                            />
                          </section>
                        ))}
                    </div>
                    <h2 className="subhead">Try a prediction</h2>
                    {run.graph_revision === 2 && (
                      <Query
                        key={id}
                        id={id}
                        enabled={run.extensions.provider.enabled}
                        can={can}
                        paused={paused || offline}
                        busy={busy}
                        post={post}
                      />
                    )}
                    <Integrations data={run.extensions} id={id} />
                  </>
                )}
                {view === "incidents" && (
                  <div className="grid historyLayout">
                    <section>
                      <h2>
                        <Activity size={21} />
                        Incident history
                      </h2>
                      {!snap.list.length ? (
                        <p>
                          No incidents yet. Choose Inject fault to test a
                          recovery.
                        </p>
                      ) : (
                        snap.list.map((x) => (
                          <a
                            key={x.id}
                            className={
                              i?.id === x.id ? "choice picked" : "choice"
                            }
                            aria-current={i?.id === x.id ? "page" : undefined}
                            href={url("incidents/" + x.id)}
                          >
                            <b>
                              {names[x.node]} · {human(x.symptom)}
                            </b>
                            <br />
                            Tick {x.tick} · {human(x.state)}
                          </a>
                        ))
                      )}
                    </section>
                    <Trace i={i} full />
                  </div>
                )}
                {view === "lab" && (
                  <div className="grid">
                    <section className="lab">
                      <div className="scope">
                        <ShieldCheck size={16} /> Sandbox only · Demand forecast
                      </div>
                      <h2>
                        <FlaskConical size={21} />
                        Test the active forecast
                      </h2>
                      <p>Demand forecast · version {demand?.version}</p>
                      <p>
                        Changes apply only to the synthetic forecast. The worker
                        continues if you close this page.
                      </p>
                      <div className="takeaway" aria-live="polite">
                        <b>{human(kind)}</b>
                        <p>{consequences[kind]}</p>
                        {feeds(snap.graph, "demand")}
                      </div>
                      <div className="actions">
                        <label>
                          Fault type
                          <select
                            aria-label="Fault"
                            value={kind}
                            onChange={(e) => K(e.target.value)}
                          >
                            {[
                              "forecast_bias",
                              "malformed",
                              "timeout",
                              "benign_shift",
                            ].map((k) => (
                              <option value={k} key={k}>
                                {human(k)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Ticks{" "}
                          <input
                            type="number"
                            min={1}
                            max={20}
                            value={ticks}
                            onChange={(e) => T(+e.target.value)}
                          />
                        </label>
                        <button
                          disabled={
                            !can ||
                            offline ||
                            paused ||
                            busy ||
                            !Number.isInteger(ticks) ||
                            ticks < 1 ||
                            ticks > 20 ||
                            !!(i && !i.closed_at)
                          }
                          className="primary"
                          onClick={async () => {
                            if (
                              confirm(
                                "Apply " +
                                  human(kind) +
                                  " to this session’s demand forecast" +
                                  " for " +
                                  ticks +
                                  " ticks?",
                              )
                            ) {
                              const x = await post("/runs/" + id + "/faults", {
                                kind,
                                node: "demand",
                                ticks,
                              });
                              if (x)
                                N(
                                  "Queued · Waiting for the next forecast check",
                                );
                            }
                          }}
                        >
                          Queue fault
                        </button>
                      </div>
                      <p>
                        {!can
                          ? "Operator access required."
                          : paused
                            ? "Resume this run first."
                            : i && !i.closed_at
                              ? "An incident is already open. Wait for it to close before testing again."
                              : !Number.isInteger(ticks) ||
                                  ticks < 1 ||
                                  ticks > 20
                                ? "Enter a whole number from 1 to 20."
                                : "Each tick takes about five seconds."}
                      </p>
                    </section>
                    <Trace i={i} />
                  </div>
                )}
                {view === "memory" && (
                  <>
                    {business && <Learning />}
                    <section>
                      <h2>
                        <History size={21} />
                        Verified history
                      </h2>
                      <p>
                        Successes / observed attempts · {policies[run.mode]}.
                        Scores use a smoothed success rate and estimated cost.
                      </p>
                      {!snap.memory.stats.length && "No verified outcomes yet."}
                      <Ranking
                        title="Verified success by repair"
                        unit="%"
                        entries={snap.memory.stats
                          .filter((x: any) => x.trials > 0)
                          .map((x: any) => ({
                            name: human(x.strategy) + " · " + human(x.bucket),
                            value: (100 * x.successes) / x.trials,
                            note:
                              x.successes +
                              " successful changes out of " +
                              x.trials +
                              " attempts for " +
                              human(x.strategy) +
                              ".",
                          }))}
                      />
                      {snap.memory.stats.map((x: any) => (
                        <div className="choice" key={x.bucket + x.strategy}>
                          <b>
                            {human(x.strategy)} · {x.successes}/{x.trials}
                          </b>
                          <p>
                            Last updated{" "}
                            {new Date(x.updated_at).toLocaleString()}
                          </p>
                        </div>
                      ))}
                      <Evidence
                        data={snap.memory.patterns}
                        title="Recurring patterns and evidence"
                      />
                      <Evidence
                        data={snap.memory.items}
                        title="Outcome ledger"
                      />
                    </section>
                    {i && <Trace i={i} />}
                  </>
                )}
                {view === "governance" && (
                  <section>
                    <h2>
                      <ShieldCheck size={21} />
                      Run controls · {run.status}
                    </h2>
                    <div className="trackSummary">
                      <div>
                        <small>Current role</small>
                        <b>{role}</b>
                      </div>
                      <div>
                        <small>Repair policy</small>
                        <b>{run.mode}</b>
                      </div>
                      <div>
                        <small>Review</small>
                        <b>{run.review ? "Required" : "Policy controlled"}</b>
                      </div>
                    </div>
                    <h3>
                      <Cpu size={17} />
                      {run.extensions.provider.enabled
                        ? "Gemini configured"
                        : "Local rules active"}
                    </h3>
                    <p>
                      {run.extensions.provider.model} ·{" "}
                      {run.extensions.provider.reason} ·{" "}
                      {run.extensions.requests_used}/{run.extensions.limit}{" "}
                      provider attempts used. Only adaptive runs request
                      rankings. Each decision records the actual mode.
                    </p>
                    <p>
                      Operators control simulations. Reviewers decide pending
                      requests. Nexora can only apply permitted repairs.
                    </p>
                    {i?.approvals.map((a: any) => (
                      <div key={a.id}>
                        Repair request · {human(a.verdict)}
                        {a.verdict === "pending" &&
                          role === "reviewer" &&
                          ["approve", "reject"].map((verdict) => (
                            <button
                              key={verdict}
                              onClick={() =>
                                post("/runs/" + id + "/approvals/" + a.id, {
                                  verdict,
                                  expected_revision: a.revision,
                                })
                              }
                            >
                              {verdict}
                            </button>
                          ))}
                      </div>
                    ))}
                    <p>
                      Permitted repairs · policy {snap.policy.version} ·{" "}
                      {snap.policy.allowed_actions.map(human).join(" · ")}
                    </p>
                    <Evidence data={snap.policy} title="Frozen thresholds" />
                  </section>
                )}
              </>
            )}
          </article>
        </main>
      </div>
    </>
  );
}
