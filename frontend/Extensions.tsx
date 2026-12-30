import { useState } from "react";
import { Headphones, Plug, UserRoundMinus } from "lucide-react";

export type Extensions = {
  provider: { enabled: boolean; reason: string; model: string };
  requests_used: number;
  limit: number;
  external: {
    id: string;
    name: string;
    version: string;
    adapter: string;
    latest?: {
      samples: number;
      latency_ms: number;
      error_rate: number;
      created_at: string;
    };
  }[];
};
type ToolsProps = {
  id: string;
  enabled: boolean;
  can: boolean;
  paused: boolean;
  busy: boolean;
  post: (path: string, body: object) => Promise<any>;
};

export function Query({ id, enabled, can, paused, busy, post }: ToolsProps) {
  const [sku, setSku] = useState(3);
  const [cloud, setCloud] = useState(false);
  const [days, setDays] = useState(47);
  const [orders, setOrders] = useState(3);
  const [tickets, setTickets] = useState(2);
  const [risk, setRisk] = useState<number | null>(null);
  const [answer, setAnswer] = useState<{
    answer: string;
    mode: string;
    tick: number;
    observation_id: string;
  } | null>(null);
  const disabled = paused || busy || !can;
  return (
    <div className="cards">
      <section>
        <h2>
          <UserRoundMinus size={19} /> Churn prediction
        </h2>
        <p>
          Estimate 30-day churn from synthetic customer activity. The fitted
          logistic regression runs locally.
        </p>
        <form
          className="probe"
          onSubmit={async (e) => {
            e.preventDefault();
            setRisk(null);
            const r = await post("/runs/" + id + "/predict/churn", {
              inactive_days: days,
              orders_90d: orders,
              tickets_90d: tickets,
            });
            if (r) setRisk(r.probability);
          }}
        >
          <label>
            Inactive days
            <input
              required
              type="number"
              min={0}
              max={90}
              value={days}
              onChange={(e) => {
                setDays(+e.target.value);
                setRisk(null);
              }}
            />
          </label>
          <label>
            Orders in 90 days
            <input
              required
              type="number"
              min={0}
              max={500}
              value={orders}
              onChange={(e) => {
                setOrders(+e.target.value);
                setRisk(null);
              }}
            />
          </label>
          <label>
            Tickets in 90 days
            <input
              required
              type="number"
              min={0}
              max={100}
              value={tickets}
              onChange={(e) => {
                setTickets(+e.target.value);
                setRisk(null);
              }}
            />
          </label>
          <button type="submit" disabled={disabled} className="primary">
            Estimate churn
          </button>
        </form>
        {risk !== null && (
          <div role="status" className="choice picked">
            <strong>{(risk * 100).toFixed(1)}%</strong>Estimated churn
            probability
          </div>
        )}
      </section>
      <section>
        <h2>
          <Headphones size={20} /> Support agent
        </h2>
        <p>
          Check available stock after reservations. Only the current run’s
          inventory can be read.
        </p>
        <form
          className="probe"
          onSubmit={async (e) => {
            e.preventDefault();
            setAnswer(null);
            const r = await post("/runs/" + id + "/predict/support", {
              sku,
              use_gemini: cloud && enabled,
            });
            if (r) setAnswer(r);
          }}
        >
          <label>
            Product SKU (0–31)
            <input
              required
              type="number"
              min={0}
              max={31}
              value={sku}
              onChange={(e) => {
                setSku(+e.target.value);
                setAnswer(null);
              }}
            />
          </label>
          {enabled ? (
            <label>
              <input
                type="checkbox"
                checked={cloud}
                onChange={(e) => setCloud(e.target.checked)}
              />{" "}
              Use Gemini to request the lookup
            </label>
          ) : (
            <small>Local lookup · Gemini inactive</small>
          )}
          <button type="submit" className="primary" disabled={disabled}>
            Check availability
          </button>
        </form>
        {answer && (
          <div className="choice picked" role="status">
            {answer.answer}
            <br />
            <small>
              {answer.mode} · Check {answer.tick}
            </small>
          </div>
        )}
        {(!can || paused) && (
          <p>
            {!can
              ? "Operator access required for both tools."
              : "Resume this run to use the tools."}
          </p>
        )}
      </section>
    </div>
  );
}

export function Integrations({ data, id }: { data: Extensions; id: string }) {
  const [copy, setCopy] = useState("Copy reference for an integration");
  return (
    <section>
      <h2>
        <Plug size={20} /> External models
      </h2>
      <p>Connected models share health readings. Nexora cannot change them.</p>
      <button
        className="technicalExport"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(id);
            setCopy("Reference copied");
          } catch {
            setCopy("Allow clipboard access and retry");
          }
        }}
      >
        {copy}
      </button>
      {!data.external.length && (
        <p>No external models registered for this run.</p>
      )}
      {data.external.map((m) => (
        <div className="choice" key={m.id}>
          <b>
            {m.name} · {m.version}
          </b>{" "}
          · {m.adapter.replaceAll("_", " ")}
          <p>
            {m.latest
              ? m.latest.samples +
                " samples · " +
                m.latest.latency_ms.toFixed(2) +
                " ms · " +
                (100 * m.latest.error_rate).toFixed(1) +
                "% errors · " +
                new Date(m.latest.created_at).toLocaleString()
              : "Awaiting first measurement"}
          </p>
        </div>
      ))}
    </section>
  );
}
