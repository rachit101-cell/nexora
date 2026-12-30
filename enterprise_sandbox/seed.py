import argparse
from dataclasses import dataclass

import joblib
import networkx as nx
import numpy as np
from sklearn.ensemble import ExtraTreesRegressor, IsolationForest, RandomForestRegressor
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import OneHotEncoder

from backend import db
from enterprise_sandbox.services import train_churn

SKU = np.arange(32)
SPLITS = {
    "train": [0, 140],
    "calibration": [140, 170],
    "shadow": [170, 200],
    "verify": [200, 240],
}


def graph(g=db.G):
    nodes = {x["id"]: x for x in g["nodes"]}
    if (
        len(nodes) != len(g["nodes"])
        or set(nodes)
        != {"demand", "inventory", "recommend", "fraud", "churn", "support"}
        or g["enterprise"] != db.ORG
    ):
        raise ValueError("Invalid manifest")
    for name, n in nodes.items():
        if (
            n["versions"] != (["v1", "v2"] if name == "demand" else ["v1"])
            or n["active"] not in n["versions"]
        ):
            raise ValueError("Version")
    dag = nx.DiGraph()
    dag.add_nodes_from(nodes)
    dag.add_edges_from(g["edges"])
    if (
        set(dag) != set(nodes)
        or not nx.is_directed_acyclic_graph(dag)
        or set(dag.edges)
        != {
            ("demand", "inventory"),
            ("inventory", "recommend"),
            ("inventory", "support"),
        }
        or len(g["edges"]) != 3
    ):
        raise ValueError("Invalid DAG")
    return dag


@dataclass
class Batch:
    ref: str
    x: np.ndarray
    y: np.ndarray | None
    stock: np.ndarray
    diagnostic: np.ndarray
    transactions: np.ndarray


def batch(base, rng, day, ref):
    promo = rng.binomial(1, 0.2, 32)
    price = rng.uniform(0.8, 1.2, 32)
    y = np.maximum(
        0,
        np.rint(
            base * (1 + 0.30 * promo + 0.12 * (day % 7 >= 5)) / price
            + rng.normal(0, 2, 32)
        ),
    )
    return Batch(
        ref,
        np.column_stack((SKU, np.full(32, day % 7), promo, price)),
        y,
        rng.integers(0, 26, 32),
        rng.normal(size=32),
        transactions(rng, 32),
    )


def transactions(rng, n):
    return np.column_stack(
        (rng.lognormal(4, 1, n), rng.poisson(3, n), rng.integers(1, 2000, n))
    )


def features(enc, x):
    return np.column_stack((enc.transform(x[:, [0]]), x[:, 1] >= 5, x[:, 2:]))


def train(seed=42):
    rng = np.random.default_rng(seed)
    base = rng.uniform(15, 65, 32)
    days = [batch(base, rng, i, str(i)) for i in range(240)]
    x = np.vstack([b.x for b in days[:140]])
    y = np.concatenate([b.y for b in days[:140]])
    enc = OneHotEncoder(sparse_output=False).fit(x[:, [0]])
    X = features(enc, x)
    models = {
        v: cls(n_estimators=48, random_state=seed, n_jobs=1).fit(X, y)
        for v, cls in [("v1", RandomForestRegressor), ("v2", ExtraTreesRegressor)]
    }
    cal = days[140:170]
    cx = features(enc, np.vstack([b.x for b in cal]))
    cy = np.concatenate([b.y for b in cal])
    mae = {v: float(np.mean(abs(m.predict(cx) - cy))) for v, m in models.items()}
    if not all(0 < a < 10 for a in mae.values()):
        raise ValueError("Calibration failed")
    counts = rng.poisson(1, (140, 32))
    fraud = IsolationForest(n_estimators=24, random_state=seed, n_jobs=1).fit(
        transactions(np.random.default_rng(seed + 1), 2000)
    )
    churn, quality = train_churn(seed)
    meta = dict(
        churn=quality,
        seed=seed,
        features=["sku_one_hot", "weekend", "promotion", "price"],
        splits=SPLITS,
        mae=mae,
        versions=db.G["nodes"],
    )
    return dict(
        base=base,
        days=days,
        models=models,
        encoder=enc,
        fraud=fraud,
        churn=churn,
        similarity=cosine_similarity(counts.T),
        meta=meta,
    )


def seed(e, seed=42, path=db.ART):
    graph()
    path.mkdir(exist_ok=True, parents=True)
    file = path / f"retail-{seed}.joblib"
    if not file.exists():
        obj = train(seed)
        tmp = file.with_suffix(".tmp")
        joblib.dump(obj, tmp, compress=2)
        tmp.replace(file)
    obj = joblib.load(file)
    if "churn" not in obj:
        obj["churn"], obj["meta"]["churn"] = train_churn(seed)
        obj["meta"]["versions"] = db.G["nodes"]
        temporary = file.with_suffix(".upgrade")
        joblib.dump(obj, temporary, compress=2)
        temporary.replace(file)
    meta = obj["meta"]
    file.with_suffix(".json").write_text(db.dump(meta))
    with db.tx(e, True) as d:
        if d.one("select * from versions where artifact_ref<>?", file.name):
            raise ValueError("Use a separate database for new training seeds")
        for n in db.G["nodes"]:
            name = n["id"]
            d.sql("insert or ignore into departments values(?,?,?)", name, db.ORG, name)
            d.sql(
                "insert or ignore into models values(?,?,?,?,?,1,?)",
                name,
                db.ORG,
                name,
                n["kind"],
                n["active"],
                db.dump(db.P["allowed_actions"] if name == "demand" else []),
            )
            for v in n["versions"]:
                d.sql(
                    "insert or ignore into versions values(?,?,?,?,?)",
                    name,
                    v,
                    file.name,
                    meta["mae"].get(v) if name == "demand" else None,
                    db.dump(meta),
                )
        for a, b in graph().edges:
            d.sql(
                "insert or ignore into edges values(?,2,?,?,'manifest')", db.ORG, a, b
            )
    return obj


def load(e):
    with db.tx(e) as d:
        file = d.sql("select artifact_ref from versions limit 1").scalar()
    if (
        not file
        or not file.startswith("retail-")
        or not file[7:-7].isdigit()
        or not file.endswith(".joblib")
    ):
        raise ValueError("Seed first")
    return joblib.load(db.ART / file)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=42)
    engine = db.engine()
    print(db.dump(seed(engine, p.parse_args().seed)["meta"]))
    # Register the bundled read-only comparison without importing its learning history.
    report = "2443fe591f46b51bd11f"
    directory = db.ROOT / "benchmarks/results" / report
    if all(
        (directory / name).is_file()
        for name in ("summary.json", "trials.csv", "config.json")
    ):
        with db.tx(engine, True) as d:
            d.sql(
                "insert or ignore into benchmarks values(?,?,?,'complete',?)",
                report,
                db.ORG,
                db.dump(
                    dict(
                        source="Recorded Windows comparison",
                        seeds=list(range(101, 111)),
                        modes=["observe", "fixed", "adaptive"],
                    )
                ),
                report,
            )


if __name__ == "__main__":
    from enterprise_sandbox.seed import main as entry

    entry()
