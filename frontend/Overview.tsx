import { useState } from "react";
import {
  ArrowRight,
  ChartSpline,
  CircleCheck,
  CircleDashed,
  TriangleAlert,
} from "lucide-react";
import type { Observation, Model } from "./pages/index";

export function Mark() {
  return (
    <svg viewBox="0 0 40 40" width="36" height="36" aria-hidden="true">
      <defs>
        <linearGradient id="brand" x2=".85" y2="1">
          <stop stopColor="#47cbff" />
          <stop offset=".5" stopColor="#197aff" />
          <stop offset="1" stopColor="#4247e4" />
        </linearGradient>
      </defs>
      <path
        d="M2 32V9C2 2 11 1 15 6l13 17V9a5 5 0 0 1 10 0v22c0 7-9 8-13 3L12 17v15a5 5 0 0 1-10 0"
        fill="url(#brand)"
      />
      <path
        d="M12 17 4 7Q8 13 2 32c0 6 10 7 10 0M28 23l8 10q-4-6 2-24c0-6-10-7-10 0"
        fill="#1549cc"
        opacity=".35"
      />
    </svg>
  );
}

export function health(model: Model, limit: number, affected: string[]) {
  const o = model.latest;
  if (!o) return "Waiting";
  if (
    !o.valid ||
    affected.includes(model.id) ||
    (model.id === "demand" && o.metrics.mae > limit)
  )
    return "Attention";
  if (model.id === "demand" && o.metrics.mae == null) return "Waiting";
  return "Healthy";
}

export function FleetHealth({
  models,
  limit,
  affected,
  href,
}: {
  models: Model[];
  limit: number;
  affected: string[];
  href: string;
}) {
  const states = models.map((x) => health(x, limit, affected));
  const n = states.length;
  const count = states.filter((x) => x === "Healthy").length;
  const arc = 360 / n;
  return (
    <section className="health">
      <div className="row">
        <h2>Fleet health</h2>
        <a href={href}>
          View fleet <ArrowRight size={15} />
        </a>
      </div>
      <div className="healthBody">
        <div className="dial">
          <svg viewBox="0 0 160 160" aria-hidden="true">
            <defs>
              <linearGradient
                id="sea"
                gradientUnits="userSpaceOnUse"
                x1="28"
                y1="149"
                x2="119"
                y2="8"
              >
                <stop stopColor="#0072ee" />
                <stop offset=".5" stopColor="#0baee0" />
                <stop offset="1" stopColor="#24d4a0" />
              </linearGradient>
              <mask id="segments">
                {states.map((s, j) => (
                  <circle
                    key={j}
                    cx="80"
                    cy="80"
                    r="68"
                    fill="none"
                    stroke="white"
                    strokeWidth="16"
                    pathLength="360"
                    strokeDasharray={arc - 6 + " 360"}
                    transform={"rotate(" + (j * arc - 87) + " 80 80)"}
                  />
                ))}
              </mask>
            </defs>
            <g mask="url(#segments)">
              {states.map((s, j) => (
                <path
                  key={j}
                  d={
                    "M80 80 L" +
                    (80 + 80 * Math.sin((j * arc * Math.PI) / 180)) +
                    " " +
                    (80 - 80 * Math.cos((j * arc * Math.PI) / 180)) +
                    " A80 80 0 0 1 " +
                    (80 + 80 * Math.sin(((j + 1) * arc * Math.PI) / 180)) +
                    " " +
                    (80 - 80 * Math.cos(((j + 1) * arc * Math.PI) / 180)) +
                    "Z"
                  }
                  fill={
                    s === "Healthy"
                      ? "url(#sea)"
                      : s === "Attention"
                        ? "#ed6c38"
                        : "#d6dde7"
                  }
                />
              ))}
            </g>
          </svg>
          <div>
            <strong>
              {count}
              <span>/{n}</span>
            </strong>
            <small>Healthy</small>
          </div>
        </div>
        <div className="breakdown">
          {(["Healthy", "Attention", "Waiting"] as const).map((label, j) => {
            const Icon = [CircleCheck, TriangleAlert, CircleDashed][j];
            return (
              <div key={label}>
                <Icon size={17} className={["good", "wait", "muted"][j]} />
                {label}
                <b>{states.filter((s) => s === label).length}</b>
              </div>
            );
          })}
        </div>
      </div>
      <div className="healthFoot">
        <span>Monitoring status</span>
        <b
          className={
            states.includes("Attention")
              ? "wait"
              : count === n
                ? "good"
                : "muted"
          }
        >
          {states.includes("Attention")
            ? "Check models"
            : count === n
              ? "All healthy"
              : "Awaiting data"}
        </b>
      </div>
    </section>
  );
}

export function Trend({ obs, limit }: { obs: Observation[]; limit: number }) {
  const [range, setRange] = useState(25),
    [tick, select] = useState<number>();
  const rows = obs
    .filter((x) => x.model_id === "demand")
    .slice(0, range)
    .reverse();
  const selected = rows.findIndex((o) => o.tick === tick);
  const active = selected >= 0 ? selected : rows.length - 1;
  const value = rows[active]?.metrics.mae;
  const top = Math.max(
    4,
    Math.ceil(Math.max(limit, ...rows.map((x) => x.metrics.mae || 0)) * 1.12),
  );
  const x = (i: number) =>
    rows.length < 2 ? 50 : (i * 100) / (rows.length - 1);
  const y = (v: number) => 100 - (v / top) * 100;
  const lines: { path: string; start: number; end: number }[] = [];
  rows.forEach((o, j) => {
    const v = o.metrics.mae;
    if (v == null) return;
    const prev = rows[j - 1]?.metrics.mae;
    if (prev == null) {
      lines.push({ path: "M " + x(j) + " " + y(v), start: x(j), end: x(j) });
      return;
    }
    const line = lines[lines.length - 1],
      dx = (x(j) - x(j - 1)) * 0.4;
    line.path +=
      " C " +
      (x(j - 1) + dx) +
      " " +
      y(prev) +
      " " +
      (x(j) - dx) +
      " " +
      y(v) +
      " " +
      x(j) +
      " " +
      y(v);
    line.end = x(j);
  });
  return (
    <section className="trend">
      <div className="row">
        <h2>Forecast error</h2>
        <div className="range" role="group" aria-label="Tick window">
          {[10, 25, 50].map((n) => (
            <button
              key={n}
              aria-pressed={range === n}
              onClick={() => {
                setRange(n);
                select(undefined);
              }}
            >
              {n} ticks
            </button>
          ))}
        </div>
      </div>
      {!rows.length ? (
        <div className="empty">
          <ChartSpline />
          Waiting for the first tick…
        </div>
      ) : (
        <>
          <div className="measure">
            <strong>{value == null ? "—" : value.toFixed(2)}</strong>
            <span>
              {value == null ? "Awaiting results" : "items off on average"}
            </span>
            {selected >= 0 ? (
              <small>Tick {tick}</small>
            ) : (
              <small
                className={
                  value == null ? "muted" : value > limit ? "bad" : "good"
                }
              >
                {value == null
                  ? ""
                  : value > limit
                    ? "Above threshold"
                    : "Within threshold"}
              </small>
            )}
          </div>
          <div
            className="plot"
            role="slider"
            tabIndex={0}
            aria-label="Forecast error by tick"
            aria-valuemin={rows[0].tick}
            aria-valuemax={rows.at(-1)?.tick}
            aria-valuenow={rows[active]?.tick}
            aria-valuetext={
              "Tick " +
              rows[active]?.tick +
              ", MAE " +
              (value?.toFixed(2) ?? "unavailable")
            }
            onKeyDown={(e) => {
              if (["ArrowRight", "ArrowLeft", "Home", "End"].includes(e.key)) {
                e.preventDefault();
                select(
                  rows[
                    e.key === "Home"
                      ? 0
                      : e.key === "End"
                        ? rows.length - 1
                        : Math.max(
                            0,
                            Math.min(
                              rows.length - 1,
                              active + (e.key === "ArrowRight" ? 1 : -1),
                            ),
                          )
                  ].tick,
                );
              }
            }}
            onPointerMove={(e) => {
              const b = e.currentTarget.getBoundingClientRect();
              select(
                rows[
                  Math.round(
                    Math.max(0, Math.min(1, (e.clientX - b.left) / b.width)) *
                      (rows.length - 1),
                  )
                ]?.tick,
              );
            }}
            onPointerLeave={() => select(undefined)}
            onBlur={() => select(undefined)}
          >
            {[0, 1, 2, 3, 4].map((v) => (
              <div key={v} className="gridline" style={{ top: v * 25 + "%" }}>
                <small>{+(top * (1 - v / 4)).toFixed(2)}</small>
              </div>
            ))}
            <svg
              width="100%"
              height="100%"
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <defs>
                <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
                  <stop stopColor="#138aff" stopOpacity=".34" />
                  <stop offset="1" stopColor="#479aff" stopOpacity=".015" />
                </linearGradient>
              </defs>
              {lines.map(({ path, start, end }, j) => (
                <g key={j}>
                  <path
                    d={path + " L " + end + " 100 L " + start + " 100 Z"}
                    fill="url(#sky)"
                  />
                  <path
                    d={path}
                    fill="none"
                    stroke="#0975f6"
                    strokeWidth="3"
                    vectorEffect="non-scaling-stroke"
                    strokeLinecap="round"
                  />
                </g>
              ))}
            </svg>
            <div className="threshold" style={{ top: y(limit) + "%" }} />
            {rows.map((r, j) =>
              r.metrics.mae != null &&
              (j === active ||
                r.metrics.mae > limit ||
                (rows[j - 1]?.metrics.mae == null &&
                  rows[j + 1]?.metrics.mae == null)) ? (
                <i
                  key={r.id}
                  className={j === active ? "point current" : "point"}
                  style={{
                    left: x(j) + "%",
                    top: y(r.metrics.mae) + "%",
                    background: r.metrics.mae > limit ? "#d44335" : "#0975f6",
                  }}
                />
              ) : null,
            )}
            {selected >= 0 && (
              <>
                <span className="guide" style={{ left: x(active) + "%" }} />
                <div
                  className="historyTip"
                  style={{
                    position: "absolute",
                    pointerEvents: "none",
                    left: "clamp(86px," + x(active) + "%,100% - 86px)",
                    bottom: "55%",
                  }}
                >
                  Check {tick}
                  <b>
                    {value == null
                      ? "No reading"
                      : value.toFixed(2) + " items off"}
                  </b>
                  {value != null &&
                    (value > limit
                      ? "Above alert limit"
                      : "Within alert limit")}
                </div>
              </>
            )}
            {Array.from(
              new Set(
                Array.from({ length: 5 }, (_, j) =>
                  Math.round(((rows.length - 1) * j) / 4),
                ),
              ),
            ).map((j) => (
              <small key={j} className="tick" style={{ left: x(j) + "%" }}>
                {rows[j].tick}
              </small>
            ))}
          </div>
          <div className="legend">
            <span>Average error per check</span>
            <span>Alert limit · {limit.toFixed(2)}</span>
          </div>
        </>
      )}
    </section>
  );
}
