"""Compile one bounded business action. All estimated states are disposable."""

from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from backend import db, gemini

from . import POLICY
from .connectors import Unavailable, check, natural


class Strict(BaseModel, strict=True, extra="forbid", allow_inf_nan=False):
    pass


class Move(Strict):
    tool: str
    amount: int = Field(ge=1, le=10)


class Workflow(Strict):
    kind: Literal["business"] = "business"
    cid: str
    goal_id: str
    goal_revision: int
    connection_revision: int
    run_revision: int
    revision: int
    policy: str
    evidence: list[str] = Field(min_length=1, max_length=2)
    action: Move
    predicted: dict[str, int]
    steps: tuple[str, ...] = (
        "read",
        "simulate",
        "check",
        "apply",
        "verify",
        "compensate_if_failed",
    )


class Advice(Strict):
    ranked_ids: list[str] = Field(max_length=10)
    evidence_ids: list[str] = Field(min_length=1, max_length=2)
    summary: str = Field(min_length=1, max_length=400)
    abstain: bool


def explain(e, c, p):
    ids = [x["id"] for x in p["options"] if x["eligible"]]
    if not ids or not gemini.status()["enabled"]:
        return "Local rules"
    evidence = p["workflow"]["evidence"]
    safe = [
        {k: x[k] for k in ("id", "score", "gain")}
        for x in p["options"]
        if x["eligible"]
    ]
    body = dict(
        systemInstruction={
            "parts": [
                {
                    "text": "Rank only feasible IDs. Cite supplied evidence IDs. No tools. Explain tradeoffs without claiming execution. Return ranked_ids, evidence_ids, summary, abstain as JSON."
                }
            ]
        },
        contents=[
            dict(
                role="user",
                parts=[dict(text=db.dump(dict(choices=safe, evidence_ids=evidence)))],
            )
        ],
        generationConfig=dict(
            responseMimeType="application/json", temperature=0, maxOutputTokens=600
        ),
    )
    part, mode = gemini.call(e, c["run_id"], "planner", body)
    if not part:
        return mode
    try:
        advice = Advice.model_validate_json(part["text"])
        for values, allowed in [
            (advice.ranked_ids, ids),
            (advice.evidence_ids, evidence),
        ]:
            if len(set(values)) != len(values) or not set(values) <= set(allowed):
                raise ValueError
        if advice.abstain or not advice.ranked_ids or not advice.summary.strip():
            raise ValueError
        return mode + " advisory ranking " + ", ".join(advice.ranked_ids)
    except (TypeError, KeyError, ValueError, ValidationError):
        return "Local rules · invalid or abstaining advisor"


def bucket(c, g, s):
    return db.dump(
        [
            "business",
            c["org"],
            c["run_id"],
            c["alias"],
            g["metric"],
            g["target"],
            g["revision"],
            g["policy"],
            g["units"],
            s["metrics"][g["metric"]] // 10,
        ]
    )


def compile_plan(a, c, g, s, refs, history=None):
    check(
        g["metric"] == a.catalog["goal"]["metric"]
        and g["units"] == a.catalog["units"]
        and g["policy"] == POLICY
        and g["direction"] == "at_most"
    )
    before = a.metric(s["state"])
    check(natural(before) and db.dump(s["metrics"]) == db.dump({g["metric"]: before}))
    gap = max(0, before - g["target"])
    options = []
    for q in a.candidates(g, s):
        action = Move(tool=a.tool, amount=q)
        wins, n = (history or {}).get(str(q), (0, 0))
        prior = (wins + 1) / (n + 2)
        reason = ""
        after = None
        predicted = None
        gain = 0
        try:
            predicted = a.simulate(action.model_dump(), s)
            after = a.metric(predicted)
            gain = (gap - max(0, after - g["target"])) / max(1, gap)
            if not gap:
                reason = "Target already met"
            elif gain <= 0 or after > g["target"]:
                reason = "Mandatory target missed"
            elif a.move(predicted.copy(), -q) != s["state"]:
                reason = "Not reversible"
        except Unavailable:
            reason = "Protected constraint"
        score = round(0.70 * gain + 0.20 * prior - 0.10 * q / a.limit, 8)
        options.append(
            dict(
                id="a" + str(q),
                action=action.model_dump(),
                after=after,
                predicted=predicted,
                gain=gain,
                passes=wins,
                attempts=n,
                prior=prior,
                score=score,
                eligible=not reason,
                reason=reason,
            )
        )
    ranked = sorted(
        [x for x in options if x["eligible"]],
        key=lambda x: (
            -x["score"] if g["mode"] == "adaptive" else 0,
            x["action"]["amount"],
            x["id"],
        ),
    )
    options.append(dict(id="abstain", after=before, eligible=False, reason="No change"))
    workflow = None
    if ranked:
        best = ranked[0]
        workflow = Workflow(
            cid=c["id"],
            goal_id=g["id"],
            goal_revision=g["revision"],
            connection_revision=c["revision"],
            run_revision=c["run_revision"],
            revision=s["revision"],
            policy=POLICY,
            evidence=refs,
            action=Move(**best["action"]),
            predicted=best["predicted"],
        ).model_dump(mode="json")
    return dict(
        workflow=workflow,
        before=before,
        metric=g["metric"],
        units=g["units"],
        target=g["target"],
        mode=g["mode"],
        options=options,
        order=[x["id"] for x in ranked],
        bucket=bucket(c, g, s),
        reason="Target met"
        if not gap
        else "No permitted move meets the target"
        if not ranked
        else "Eligible",
        evidence=refs,
    )


def validate(a, c, g, s, refs, w, history=None):
    parsed = Workflow.model_validate_json(db.dump(w))
    check(len(set(refs)) == 2 and len(refs) == 2)
    expected = compile_plan(a, c, g, s, refs, history)["workflow"]
    check(expected and db.dump(expected) == db.dump(w))
    return parsed.action.model_dump()
