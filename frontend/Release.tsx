import { useState } from "react";
import rows from "./releaseTrials.json";
import { ChartNoAxesColumn, ArrowRight } from "lucide-react";

const evaluation = rows.filter((r) => r.part === "evaluation");
const controls = evaluation.filter((r) => r.healthy);
const issues = evaluation.filter((r) => r.feasible);
const modes = ["observe", "fixed", "adaptive"];
const retry = rows.filter((r) => r.scores);
const names: Record<string, string> = {
  observe: "Observe only",
  fixed: "Fixed policy",
  adaptive: "Adaptive policy",
};
export function Learning() {
  const [seed, choose] = useState(retry[0]?.seed);
  const selected = retry.filter((r) => r.seed === seed);
  if (!selected.length) return null;
  return (
    <section className="learn">
      <div className="row">
        <h2>How failure changed the next choice</h2>
        <select
          value={seed}
          aria-label="Experiment seed"
          onChange={(e) => choose(e.target.value)}
        >
          {Array.from(new Set(retry.map((r) => r.seed))).map((s) => (
            <option key={s} value={s}>
              Seed {s}
            </option>
          ))}
        </select>
      </div>
      <p>
        Recorded SaaS experiment · Each failed increase lowered the score for
        adding one worker. Higher scores rank first.
      </p>
      <div className="scoreGrid">
        {selected.map((x, i) => (
          <div key={i}>
            <small>
              {x.part === "training" ? "Trial " + (i + 1) : "Evaluation"}
            </small>
            <strong>{x.scores?.[0].toFixed(3)}</strong>
            <span>vs {x.scores?.[1].toFixed(3)} for two</span>
            <b>{x.status === "compensated" ? "Reversed" : x.status}</b>
          </div>
        ))}
      </div>
    </section>
  );
}
export function Release() {
  const [scope, select] = useState("all");
  const subset = issues.filter((x) => scope === "all" || x.case === scope);
  const count = (mode: string, kind: string) =>
    issues.filter(
      (x) => x.mode === mode && x.case === kind && x.status === "verified",
    ).length;
  const difference =
    count("adaptive", "retry_load") - count("fixed", "retry_load");
  return (
    <section className="release">
      <div className="row">
        <h2>
          <ChartNoAxesColumn />
          Verified corrections
        </h2>
        <select
          aria-label="Workload"
          value={scope}
          onChange={(e) => select(e.target.value)}
        >
          <option value="all">All feasible breaches</option>
          <option value="feasible">Ordinary cases</option>
          <option value="retry_load">Retry load</option>
          <option value="lost_receipt">Missing receipt</option>
          <option value="stale">Stale state</option>
        </select>
      </div>
      <p>
        Recorded release · {rows.length} synthetic trials{" "}
        <ArrowRight size={14} /> {rows.length - evaluation.length} training and{" "}
        {evaluation.length} evaluation. Each bar shows corrections out of
        initially feasible breaches.
      </p>
      {modes.map((m) => {
        const arm = subset.filter((x) => x.mode === m),
          n = arm.filter((x) => x.status === "verified").length;
        return (
          <div key={m} className="trialRow">
            <b>{names[m]}</b>
            <div>
              <i
                style={{
                  transform:
                    "scaleX(" + (arm.length ? n / arm.length : 0) + ")",
                }}
              />
            </div>
            <b>
              {n} / {arm.length}
            </b>
            <small>
              {Array.from(new Set(arm.map((x) => x.status)))
                .map(
                  (k) =>
                    arm.filter((x) => x.status === k).length +
                    " " +
                    (k === "observe" ? "observed" : k),
                )
                .join(" · ")}
            </small>
          </div>
        );
      })}
      <div className="takeaway">
        Across the full evaluation, {difference} additional adaptive corrections
        came from designed retry-load cases. Both policies corrected{" "}
        {count("fixed", "feasible")} ordinary cases. These results apply to this
        sandbox.
      </div>
      <p>
        {controls.filter((x) => x.mutations).length} interventions across{" "}
        {controls.length} healthy controls ·{" "}
        {evaluation.filter((x) => x.status === "abstained").length} abstentions
      </p>
      <details>
        <summary>Inspect evaluation rows</summary>
        {evaluation.map((x, i) => (
          <div className="alternative" key={i}>
            <b>{names[x.mode]}</b>
            <span>
              {x.case.replaceAll("_", " ")} · seed {x.seed}
            </span>
            <span>{x.status}</span>
          </div>
        ))}
      </details>
    </section>
  );
}
