import { useEffect, useId, useState } from "react";
import {
  ChartColumn,
  ChartLine,
  MessagesSquare,
  ArrowUpRight,
  Boxes,
  Headphones,
} from "lucide-react";
import { policies } from "./Owner";
export type Sample = {
  id: string;
  created: string;
  kind: string;
  reading: {
    sku?: number;
    metrics: Record<string, number>;
    state?: Record<string, number>;
  };
};
type Company = {
  id: string;
  alias: string;
  status: string;
  reason: string;
  paused: number;
  goals: { metric: string; target: number; active: number; mode: string }[];
};
const when = (s: string) =>
  new Date(s).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
const fmt = (n: number) => +n.toFixed(2);
export function Pulse({
  run,
  request,
  snapshot,
  status,
  embedded = false,
}: {
  embedded?: boolean;
  run: string;
  request: (path: string) => Promise<any>;
  snapshot: unknown;
  status: string;
}) {
  const [list, update] = useState<Company[]>([]),
    [chosen, choose] = useState(""),
    [cache, set] = useState<{ id: string; items: Sample[] }>(),
    [failed, fail] = useState(false);
  const c = list.find((x) => x.alias === chosen) || list[0];
  useEffect(() => {
    let active = true;
    async function refresh() {
      const { connections }: { connections: Company[] } = await request(
        "/business?run_id=" + run,
      );
      if (!active) return;
      const all = connections.filter((x) =>
        ["retail", "saas"].includes(x.alias),
      );
      update(all);
      const company = all.find((x) => x.alias === chosen) || all[0];
      if (!company) return;
      const { items } = await request(
        "/business/connections/" + company.id + "/snapshot",
      );
      if (active) {
        set({ id: company.id, items });
        fail(false);
      }
    }
    refresh().catch(() => {
      if (active) fail(true);
    });
    return () => {
      active = false;
    };
  }, [snapshot, chosen, run, request]);
  if (!c) return failed ? <p>Business readings unavailable.</p> : embedded ? <a href={"/business?run=" + run}>Open Business to connect a sandbox →</a> : null;
  const metric = c.alias === "retail" ? "shortage" : "backlog_growth";
  const goals = c.goals.filter((g) => g.metric === metric);
  const goal = goals.find((g) => g.active) || goals[0];
  return (
    <div className={embedded ? "" : "pulsePanel"}>
      <div className="pulseHead">
        {!embedded && <h2>Business trends</h2>}
        <div className="pulseSwitch">
          {list.map((x) => (
            <button
              type="button"
              aria-pressed={x === c}
              key={x.id}
              onClick={() => choose(x.alias)}
            >
              {x.alias === "retail" ? (
                <>
                  <Boxes size={16} />
                  Stock
                </>
              ) : (
                <>
                  <Headphones size={16} />
                  Service
                </>
              )}
            </button>
          ))}
        </div>
        <a href={"/business?run=" + run + "&company=" + c.alias}>
          Open business <ArrowUpRight size={16} />
        </a>
      </div>
      {cache?.id === c.id ? (
        <HistoryChart
          key={c.id}
          items={cache.items}
          metric={metric}
          target={goal?.target}
          automation={
            !c.paused &&
            !!goal?.active &&
            ["adaptive", "fixed"].includes(goal.mode)
          }
          status={
            failed ||
            status === "Disconnected" ||
            c.status !== "ready" ||
            c.reason
              ? "Last recorded"
              : status
          }
        />
      ) : (
        <p>{failed ? "Could not refresh readings." : "Loading readings…"}</p>
      )}
    </div>
  );
}
export function HistoryChart({
  items,
  metric,
  target,
  status,
  automation,
}: {
  items: Sample[];
  metric: string;
  target?: number;
  status: string;
  automation: boolean;
}) {
  const id = useId().replaceAll(":", "");
  const [bars, toggle] = useState(false),
    [range, windowSize] = useState(status === 'Replay' ? 40 : 20),
    [focus, pick] = useState(""),
    [q, ask] = useState(0);
  const retail = metric === "shortage",
    unit = retail ? "items" : "jobs per cycle";
  const rows = items
    .filter(
      (s) =>
        s.kind !== "discovery" && Number.isFinite(s.reading?.metrics?.[metric]),
    )
    .slice(0, range)
    .reverse();
  if (!rows.length) return <p>Waiting for the first monitored sample.</p>;
  const values = rows.map((s) => s.reading.metrics[metric]),
    n = rows.length,
    last = n - 1,
    latest = values[last],
    selected = rows.findIndex((s) => s.id === focus),
    i = selected < 0 ? last : selected;
  const top = Math.max(1, ...values, target ?? 0),
    Y = (v: number) => 94 - (86 * v) / top,
    X = (j: number) => (100 * (j + 0.5)) / n;
  const points = values.map((v, j) => X(j) + "," + Y(v)).join(" ");
  const relation = (v: number) =>
    target == null
      ? "No target set"
      : v > target
        ? fmt(v - target) + " above target"
        : v === target
          ? "At target"
          : fmt(target - v) + " below target";
  const change = latest - values[0],
    over = target == null ? 0 : values.filter((v) => v > target).length;
  const fresh =
    status === "Live" && Date.now() - Date.parse(rows[last].created) < 60000;
  const answers = [
    retail
      ? "Each check estimates how many items could be missing from the shelf for the priority product. The product can change between checks."
      : "This is how much the queue grows in one monitoring cycle. Zero means the team can keep up with incoming work, even if older jobs are still waiting.",
    n < 2
      ? "We need a second reading to compare."
      : "Across these " +
        n +
        " checks, " +
        (retail ? "the expected shortage" : "queue growth") +
        (change === 0
          ? " started and ended at " + latest + " " + unit
          : " went from " + values[0] + " to " + latest + " " + unit) +
        ". The highest reading was " +
        Math.max(...values) +
        " " +
        unit +
        ".",
    target == null
      ? "Set a business goal to compare readings against a limit."
      : "The latest reading is " +
        relation(latest).toLowerCase() +
        ". " +
        (n - over) +
        " of " +
        n +
        " readings were at or below the selected limit of " +
        target +
        " " +
        unit +
        ". This comparison uses the same limit for every point.",
  ];
  const inspect = (el: HTMLDivElement, x: number) => {
    const b = el.getBoundingClientRect();
    pick(
      rows[
        Math.min(last, Math.max(0, Math.floor(((x - b.left) * n) / b.width)))
      ].id,
    );
  };
  return (
    <div className="historyViz" data-service={!retail} data-bars={bars}>
      <div className="historyTitle">
        <div>
          <small>
            <i className={fresh ? "streamOn" : ""} />
            {fresh
              ? "Live checks"
              : status === "Paused"
                ? "Monitoring paused"
                : "Last recorded"}{" "}
            ·{" "}
            {fresh
              ? when(rows[last].created)
              : new Date(rows[last].created).toLocaleString()}{" "}
            · {status === "Replay" ? "Recorded demo" : automation ? "Goal enabled" : "Automation off"}
          </small>
          <h3>
            {retail
              ? "Projected stock shortage"
              : "Growth of the service queue"}
          </h3>
          <div className="historyNumber">
            <strong>{latest}</strong>
            {unit}
            <b
              className={target == null ? "" : latest > target ? "warn" : "ok"}
            >
              {relation(latest)}
            </b>
          </div>
        </div>
        <div className="historyTools">
          <small>Last checks</small>
          <div className="pulseSwitch">
            {[10, 20, 40].map((k) => (
              <button
                key={k}
                aria-label={"Last " + k + " checks"}
                aria-pressed={range === k}
                onClick={() => {
                  windowSize(k);
                  pick("");
                }}
              >
                {k}
              </button>
            ))}
          </div>
          <div className="pulseSwitch">
            {[ChartLine, ChartColumn].map((Icon, j) => (
              <button
                key={j}
                title={j ? "Bar chart" : "Line chart"}
                aria-label={j ? "Bar chart" : "Line chart"}
                aria-pressed={bars === !!j}
                onClick={() => toggle(!!j)}
              >
                <Icon size={18} />
              </button>
            ))}
          </div>
        </div>
      </div>
      <div
        className="historyCanvas"
        role="slider"
        tabIndex={0}
        aria-label={
          retail ? "Stock shortage by check" : "Service queue growth by check"
        }
        aria-orientation="horizontal"
        aria-valuemin={1}
        aria-valuemax={n}
        aria-valuenow={i + 1}
        aria-valuetext={
          when(rows[i].created) +
          ", " +
          values[i] +
          " " +
          unit +
          ", " +
          relation(values[i])
        }
        onPointerMove={(e) => inspect(e.currentTarget, e.clientX)}
        onPointerDown={(e) => inspect(e.currentTarget, e.clientX)}
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse") pick("");
        }}
        onBlur={() => pick("")}
        onKeyDown={(e) => {
          const k = (
            {
              ArrowLeft: i - 1,
              ArrowRight: i + 1,
              ArrowDown: i - 1,
              ArrowUp: i + 1,
              Home: 0,
              End: last,
            } as Record<string, number>
          )[e.key];
          if (e.key === "Escape") pick("");
          if (k != null) {
            e.preventDefault();
            pick(rows[Math.max(0, Math.min(last, k))].id);
          }
        }}
      >
        {[0, top / 2, top].map((v) => (
          <div key={v} className="historyGuide" style={{ top: Y(v) + "%" }}>
            <small>{fmt(v)}</small>
          </div>
        ))}
        <svg
          key={metric + bars + range}
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <defs>
            <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
              <stop stopColor="currentColor" stopOpacity=".32" />
              <stop offset="1" stopColor="currentColor" stopOpacity=".025" />
            </linearGradient>
          </defs>
          {bars ? (
            values.map((v, j) => (
              <rect
                key={rows[j].id}
                x={X(j) - 31 / n}
                width={62 / n}
                y={Y(v)}
                height={94 - Y(v)}
                fill="currentColor"
                opacity={j === i ? 1 : 0.7}
              />
            ))
          ) : (
            <>
              <polygon
                points={X(0) + ",94 " + points + " " + X(last) + ",94"}
                fill={"url(#" + id + ")"}
              />
              <polyline
                points={points}
                stroke="currentColor"
                fill="none"
                strokeWidth={3}
                strokeLinejoin="round"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
              />
            </>
          )}
        </svg>
        {target != null && (
          <div className="historyTarget" style={{ top: Y(target) + "%" }} />
        )}
        {values.map((v, j) => (
          <i
            key={rows[j].id}
            className={
              j === i
                ? "selectedDot"
                : v === 0
                  ? "historyDot zeroDot"
                  : "historyDot"
            }
            style={{ left: X(j) + "%", top: Y(v) + "%" }}
          />
        ))}
        {selected >= 0 && (
          <>
            <div className="historyCursor" style={{ left: X(i) + "%" }} />
            <div
              className="historyTip"
              style={{
                left: "clamp(86px," + X(i) + "%,100% - 86px)",
                top: Y(values[i]) > 48 ? "-5%" : "54%",
              }}
            >
              <small>
                {when(rows[i].created)}{" "}
                {retail && rows[i].reading.sku != null
                  ? " · Item " + rows[i].reading.sku
                  : ""}
              </small>
              <b>
                {values[i]} {unit}
              </b>
              {relation(values[i])}
            </div>
          </>
        )}
      </div>
      <div className="historyAxis">
        <span>{when(rows[0].created)}</span>
        {target != null && <span>Target ≤ {target}</span>}
        <span>{when(rows[last].created)}</span>
      </div>
      <div className="historyHelp">
        {n} observations · Hover, tap or use arrow keys to explore
      </div>
      <div className="historyQA">
        <div>
          {["What am I seeing?", "What changed?", "Are we on target?"].map(
            (prompt, j) => (
              <button key={j} aria-pressed={q === j} onClick={() => ask(j)}>
                {prompt}
              </button>
            ),
          )}
        </div>
        <p key={q}>
          <MessagesSquare size={18} />
          {answers[q]}
        </p>
      </div>
      <details>
        <summary>Observation values</summary>
        <p>
          {values.join(" · ")} {unit} · oldest first
        </p>
      </details>
    </div>
  );
}

type Entry = { name: string; value: number; note: string };
export function Ranking({
  entries,
  title,
  unit,
}: {
  entries: Entry[];
  title: string;
  unit: string;
}) {
  const [key, focus] = useState("");
  const valid = entries.filter((x) => Number.isFinite(x.value));
  if (!valid.length) return null;
  const top = Math.max(
    unit === "%" ? 100 : 0.001,
    ...valid.map((x) => x.value),
  );
  const selected = valid.find((x) => x.name === key);
  return (
    <div className="rankViz">
      <h3>{title}</h3>
      {valid.map((x) => (
        <button
          key={x.name}
          onPointerEnter={() => focus(x.name)}
          onPointerLeave={() => focus("")}
          onFocus={() => focus(x.name)}
          onBlur={() => focus("")}
          onClick={() => focus(x.name)}
          aria-label={x.name + " " + fmt(x.value) + unit + ". " + x.note}
        >
          <span>{x.name}</span>
          <i>
            <em style={{ transform: "scaleX(" + x.value / top + ")" }} />
          </i>
          <b>
            {fmt(x.value)}
            {unit}
          </b>
        </button>
      ))}
      <p>{selected ? selected.note : "Hover or tap a row for details."}</p>
    </div>
  );
}
export function Results({
  summary,
}: {
  summary: Record<
    string,
    { recovered: number; harmful: number; fp: number; fn: number }
  >;
}) {
  const [field, set] = useState("Recovery");
  return (
    <div className="resultViz">
      <div className="pulseSwitch">
        {["Recovery", "False alarms", "Missed"].map((x) => (
          <button key={x} aria-pressed={field === x} onClick={() => set(x)}>
            {x}
          </button>
        ))}
      </div>
      <Ranking
        title={
          field === "Recovery"
            ? "Problems fixed and verified"
            : "False alarms" === field
              ? "Alerts raised in error"
              : "Problems that went undetected"
        }
        unit={field === "Recovery" ? "%" : ""}
        entries={Object.entries(summary).map(([mode, s]) => ({
          name: policies[mode] || mode,
          value:
            field === "Recovery"
              ? (100 * s.recovered) / s.harmful
              : field === "Missed"
                ? s.fn
                : s.fp,
          note:
            (policies[mode] || mode) +
            " · " +
            s.recovered +
            " of " +
            s.harmful +
            " harmful cases recovered, " +
            s.fp +
            " false alarms and " +
            s.fn +
            " missed.",
        }))}
      />
    </div>
  );
}
