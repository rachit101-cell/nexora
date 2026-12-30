from backend import db
from backend.agents import metrics
from enterprise_sandbox.controller import infer


def verify(
    e,
    obj,
    run,
    i,
    a,
    old,
    current,
    virtual=False,
    broken=False,
    missing=False,
    restore=False,
):
    checks = []
    count = 2 if i["symptom"] != "quality" else 1
    for n in range(count):
        index = (
            200
            + (run["seed"] + i["tick"] + 4 * (a["attempts"] - 1) + 2 * int(restore) + n)
            % 40
        )
        b = obj["days"][index]

        def measured(rt, invalid=False):
            return infer(
                e, obj, b, rt, run["last_tick"], virtual, True, break_capacity=invalid
            )

        previous = metrics(measured(old))
        fresh = measured(current, broken)
        new = metrics(fresh)
        reference = (
            previous if previous["valid"] else metrics(measured(dict(old, config={})))
        )
        limit = max(
            db.P["mae_floor"], db.P["max_repaired_ratio"] * i["evidence"]["baseline"]
        )
        quality = i["symptom"] == "quality"
        gain = None
        if previous["mae"] is not None and new["mae"] is not None:
            gain = (previous["mae"] - new["mae"]) / max(previous["mae"], 1e-9)
        observed = previous["error"] == i["symptom"] or (quality and gain is not None)
        if (
            missing
            or (not restore and not observed)
            or (new["valid"] and new["mae"] is None)
        ):
            status = "unknown"
        else:
            passed = bool(
                new["valid"]
                and new["mae"] <= limit
                and new["unfilled"] <= reference["unfilled"]
                and (restore or not quality or gain >= db.P["min_gain"])
                and (restore or all(current[k] == v for k, v in a["target"].items()))
            )
            status = "pass" if passed else "fail"
        checks.append(
            dict(
                batch=b.ref,
                status=status,
                old=previous,
                new=new,
                gain=gain,
                limit=limit,
                restore=restore,
                outputs=fresh,
            )
        )
    return checks
