from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from backend import db
from backend.db import P, dump, iso, tx, uid
from backend.monitor import impact, route
from enterprise_sandbox.controller import infer

Role = Literal[
    "observer",
    "investigator",
    "planner",
    "simulator",
    "governor",
    "executor",
    "verifier",
    "learner",
    "coordinator",
]


class Message(BaseModel, extra="forbid"):
    schema_version: int = Field(default=1, serialization_alias="schema")
    run_id: str
    incident_id: str
    revision: int
    sender: Role
    recipient: Role
    kind: str
    evidence_ids: list[str]
    payload: dict


class Proposal(BaseModel, extra="forbid", strict=True):
    ranked_ids: list[str] = Field(max_length=2)
    evidence_ids: list[str] = Field(min_length=1, max_length=8)
    summary: str = Field(min_length=1, max_length=300)
    abstain: bool


def proposal(raw, options, evidence):
    if raw is None:
        return None, "Rules • provider disabled"
    try:
        p = Proposal.model_validate_json(raw)
        if (
            not set(p.ranked_ids) <= set(options)
            or not set(p.evidence_ids) <= set(evidence)
            or len(set(p.ranked_ids)) != len(p.ranked_ids)
            or len(set(p.evidence_ids)) != len(p.evidence_ids)
            or not p.summary.strip()
            or p.abstain == bool(p.ranked_ids)
        ):
            raise ValueError
        return p, "Validated"
    except (ValidationError, ValueError):
        return None, "Rules • invalid proposal"


NEXT = {
    "detected": ["investigating"],
    "investigating": ["planning", "escalated"],
    "planning": ["authorizing", "escalated"],
    "authorizing": ["awaiting_review", "executing", "escalated"],
    "awaiting_review": ["authorizing", "escalated"],
    "executing": ["verifying", "rolling_back", "escalated"],
    "verifying": ["resolved", "rolling_back", "escalated"],
    "rolling_back": ["planning", "escalated"],
}


def message(d, i, sender, recipient, kind, **payload):
    m = Message(
        run_id=i["run_id"],
        incident_id=i["id"],
        revision=i["revision"],
        sender=sender,
        recipient=recipient,
        kind=kind,
        evidence_ids=i["evidence"]["ids"],
        payload=payload,
    )
    d.sql(
        "insert into messages values(?,?,?,?,?,?,?)",
        uid(),
        i["id"],
        sender,
        recipient,
        kind,
        m.model_dump_json(by_alias=True),
        iso(),
    )


def move(d, i, state, sender, recipient, **payload):
    if state not in NEXT.get(i["state"], []):
        raise ValueError("Illegal transition")
    terminal = state in ["resolved", "escalated"]
    if not d.sql(
        "update incidents set state=?,revision=revision+1,closed_at=?,end_tick=(select last_tick from runs where id=? and ?) where id=? and revision=?",
        state,
        iso() if terminal else None,
        i["run_id"],
        terminal,
        i["id"],
        i["revision"],
    ).rowcount:
        raise ValueError("Stale revision")
    i.update(state=state, revision=i["revision"] + 1)
    message(d, i, sender, recipient, state, **payload)
    d.emit(
        i["run_id"],
        "incident.changed",
        i["id"],
        state=state,
        revision=i["revision"],
        evidence_ids=i["evidence"]["ids"],
    )


def bucket(run, i, version):
    return "|".join(
        [
            run["namespace"],
            run["mode"],
            "graph" + str(run["graph_revision"]),
            db.ORG,
            "regressor",
            i["symptom"],
            "trees",
            version,
            run["policy_version"],
        ]
    )


def rank(d, key, strategy, cost):
    stats = d.one(
        "select * from strategy_stats where bucket=? and strategy=?", key, strategy
    ) or dict(successes=0, trials=0)
    s, n = stats["successes"], stats["trials"]
    norm = min(1, cost / P["latency_limit_ms"])
    return dict(
        successes=s,
        trials=n,
        cost_ms=cost,
        normalized_cost=norm,
        score=(s + 1) / (n + 2) - P["selection_cost_weight"] * norm,
    )


def metrics(out):
    m = out["demand"]
    inv = out["inventory"]["metrics"]
    rec = out["recommend"]["metrics"]
    ok = all(
        x["valid"] and x["latency_ms"] <= P["latency_limit_ms"] for x in out.values()
    ) and inv.get("capacity_ok", False)
    if ok:
        allowed = {
            j
            for j, (s, a, h) in enumerate(
                zip(inv["stock"], inv["allocation"], inv["reservations"])
            )
            if s + a > h
        }
        ok = (
            set(rec["products"]) == allowed
            and set(out["support"]["metrics"]["available_skus"]) == allowed
            and set(rec["excluded"]) == set(range(32)) - allowed
        )
    return dict(
        valid=ok,
        mae=m["metrics"].get("mae"),
        unfilled=inv.get("unfilled"),
        capacity_ok=inv.get("capacity_ok"),
        units=inv.get("units"),
        latency_ms=m["latency_ms"],
        batch=m["metrics"]["batch"],
        error=m["metrics"].get("error"),
    )


def target(current, strategy):
    if strategy not in ["switch_version", "restore_checkpoint"]:
        raise ValueError("Unsupported tool")
    v = current["version"]
    if strategy == "switch_version":
        v = "v2" if v == "v1" else "v1"
    return dict(version=v, config={}, revision=current["revision"] + 1)


def simulate(e, obj, run, i, current, virtual=False, broken=False):
    b = obj["days"][170 + (run["seed"] + i["tick"]) % 30]
    t = run["last_tick"]

    def assess(rt, broken=False):
        return metrics(infer(e, obj, b, rt, t, virtual, True, break_capacity=broken))

    old = assess(current)
    reference = old if old["valid"] else assess(target(current, "restore_checkpoint"))
    result = []
    for strategy, cost in [("switch_version", 80), ("restore_checkpoint", 120)]:
        rt = target(current, strategy)
        m = assess(rt, broken and strategy == "switch_version")
        ok = bool(
            strategy in P["allowed_actions"]
            and (
                rt["version"] != current["version"] or rt["config"] != current["config"]
            )
            and m["valid"]
            and m["mae"] is not None
            and m["unfilled"] <= reference["unfilled"]
            and m["mae"] <= max(2, 1.2 * i["evidence"]["baseline"])
        )
        result.append(
            dict(
                strategy=strategy,
                target=rt,
                estimate=m,
                eligible=ok,
                cost_ms=cost,
                reason="Within constraints"
                if ok
                else "No change or failed shadow checks",
            )
        )
    result.append(
        dict(
            strategy="abstain",
            estimate=old,
            eligible=True,
            cost_ms=0,
            reason="Leave current route unchanged",
        )
    )
    return result


def authorized(d, run, i, current):
    return bool(
        run["status"] == "live"
        and run["mode"] != "observe"
        and run["org_id"] == db.ORG
        and run["graph_revision"] == i["evidence"]["graph_revision"] in (1, 2)
        and run["policy_version"] == P["version"]
        and d.one("select config_json from policies where version=?", P["version"])[
            "config"
        ]
        == P
        and i["node"] == "demand"
        and current["run_id"] == run["id"] == i["run_id"]
        and i["evidence"]["affected"]
        == (
            ["demand", "inventory", "recommend"]
            + (["support"] if run["graph_revision"] == 2 else [])
        )
    )


def coordinate(e, obj, id, virtual=False, broken=False):
    with tx(e, True) as d:
        i = d.one("select * from incidents where id=?", id)
        run = d.one("select * from runs where id=?", i["run_id"])
        r = run["id"]
        current = route(d, r)
        if run["status"] != "live" or run["mode"] == "observe":
            return
        if i["state"] == "detected":
            move(
                d, i, "investigating", "observer", "investigator", symptom=i["symptom"]
            )
            obs = d.rows(
                "select * from observations where run_id=? and tick=?", r, i["tick"]
            )
            if (
                not authorized(d, run, i, current)
                or current["revision"] != i["evidence"]["route_revision"]
                or impact(i["node"], obs) != i["evidence"]["affected"]
            ):
                return move(
                    d,
                    i,
                    "escalated",
                    "investigator",
                    "coordinator",
                    reason="Stale or incomplete lineage",
                )
            move(
                d,
                i,
                "planning",
                "investigator",
                "planner",
                hypotheses=[
                    dict(
                        root=i["node"],
                        rank=1,
                        basis=i["symptom"],
                        affected=i["evidence"]["affected"],
                        uncertainty="Root symptom observed, cause unknown",
                    )
                ],
            )
        if i["state"] != "planning":
            return
    options = simulate(e, obj, run, i, current, virtual, broken)
    with tx(e, True) as d:
        latest = d.one("select * from runs where id=?", r)
        if (
            not authorized(d, latest, i, current)
            or route(d, r) != current
            or latest["revision"] != run["revision"]
        ):
            return
        previous = d.rows("select selected from decisions where incident_id=?", id)
        key = bucket(run, i, current["version"])
        caps = d.one("select capabilities_json from models where id='demand'")[
            "capabilities"
        ]
        for x in options[:-1]:
            x.update(rank(d, key, x["strategy"], x["cost_ms"]))
            if x["strategy"] not in caps or dict(selected=x["strategy"]) in previous:
                x.update(eligible=False, reason="Unavailable or already tried")
        eligible = [x for x in options[:-1] if x["eligible"]]
        if run["mode"] == "adaptive":
            eligible.sort(key=lambda x: (-x["score"], x["strategy"]))
    from backend import gemini

    recommendation, mode = gemini.propose(e, run, i, eligible)
    with tx(e, True) as d:
        latest = d.one("select * from runs where id=?", r)
        live = d.one("select revision,state from incidents where id=?", id)
        if (
            live != {"revision": i["revision"], "state": "planning"}
            or latest["revision"] != run["revision"]
            or not authorized(d, latest, i, current)
            or route(d, r) != current
        ):
            return
        caps = d.one("select capabilities_json from models where id='demand'")[
            "capabilities"
        ]
        eligible = [
            x
            for x in eligible
            if x["strategy"] in caps and x["strategy"] in P["allowed_actions"]
        ]
        if recommendation:
            order = recommendation.ranked_ids
            eligible = sorted(
                [x for x in eligible if x["strategy"] in order],
                key=lambda x: order.index(x["strategy"]),
            )
        chosen = eligible[0] if eligible and len(previous) < P["max_attempts"] else None
        message(
            d,
            i,
            "planner",
            "simulator",
            "candidates",
            strategies=[x["strategy"] for x in options],
            mode=mode,
            recommendation=recommendation.model_dump() if recommendation else None,
        )
        move(
            d,
            i,
            "authorizing",
            "simulator",
            "governor",
            eligible=[x["strategy"] for x in eligible],
        )
        decision = uid()
        selected = chosen["strategy"] if chosen else "abstain"
        d.sql(
            "insert into decisions values(?,?,?,?,?,?,?)",
            decision,
            id,
            i["revision"],
            dump(options),
            selected,
            dump(dict(bucket=key, order=[x["strategy"] for x in eligible])),
            run["mode"] + " • " + mode,
        )
        d.emit(r, "decision.created", id, selected=selected)
        if not chosen:
            return move(
                d,
                i,
                "escalated",
                "governor",
                "coordinator",
                reason="No safe untried action",
            )
        a = uid()
        review = bool(run["review"])
        move(
            d,
            i,
            "awaiting_review" if review else "executing",
            "governor",
            "executor",
            strategy=selected,
            action=a,
        )
        d.sql(
            "insert into actions values(?,?,null,?,?,?,null,?,?,?,?)",
            a,
            decision,
            a,
            "review" if review else "approved",
            current["revision"],
            len(previous) + 1,
            dump(chosen["target"]),
            db.now() + 120,
            db.now(),
        )
        if review:
            d.sql(
                "insert into approvals values(?,?,?,null,?,'pending')",
                uid(),
                a,
                i["revision"],
                db.now() + 120,
            )
        else:
            d.sql(
                "insert into jobs values(?,?,'repair',?,0,'queued',?)",
                uid(),
                r,
                a,
                dump(dict(incident=id, revision=i["revision"])),
            )
        d.audit("governor", selected, a, "review" if review else "approved")
        return a
