import threading
import time
from typing import Protocol

import networkx as nx
import numpy as np

from backend import db
from enterprise_sandbox.seed import Batch, batch, features, graph
from enterprise_sandbox.services import churn_window, support_window


class Adapter(Protocol):
    def metadata(self) -> dict: ...
    def health(self) -> bool: ...
    def predict(self, b: Batch, version: str, inputs: dict) -> dict: ...
    def evaluate(self, b: Batch, out: dict) -> dict: ...
    def capabilities(self) -> list[str]: ...


class Retail:
    def __init__(self, obj, node):
        self.obj, self.node = obj, node

    def metadata(self):
        return next(n for n in db.G["nodes"] if n["id"] == self.node)

    def health(self):
        return self.node in graph() and bool(self.obj["models"])

    def capabilities(self):
        return db.P["allowed_actions"] if self.node == "demand" else []

    def predict(self, b, version, inputs):
        m = self.obj
        if self.node == "churn":
            return churn_window(m, b.ref)
        if self.node == "support":
            return support_window(inputs["inventory"])
        if "cache" in m:
            pred, scores = m["cache"][b.ref]
            if self.node == "demand":
                return dict(forecast=pred[version])
            if self.node == "fraud":
                return dict(scores=scores)
        if self.node == "demand":
            return dict(
                forecast=m["models"][version]
                .predict(features(m["encoder"], b.x))
                .tolist()
            )
        if self.node == "fraud":
            return dict(scores=m["fraud"].score_samples(b.transactions).tolist())
        if self.node == "inventory":
            request = np.maximum(
                0, np.ceil(inputs["demand"]["forecast"]).astype(int) - b.stock
            )
            alloc = np.zeros(32, dtype=int)
            remaining = 1200
            for j in np.argsort(-request, kind="stable"):
                alloc[j] = min(request[j], remaining)
                remaining -= alloc[j]
            return dict(
                request=request.tolist(),
                allocation=alloc.tolist(),
                stock=b.stock.tolist(),
                reservations=np.rint(
                    0.8 * np.mean([day.y for day in m["days"][:140]], axis=0)
                )
                .astype(int)
                .tolist(),
            )
        inv = inputs["inventory"]
        available = np.array(inv["stock"]) + inv["allocation"] > inv["reservations"]
        order = np.argsort(-m["similarity"][int(b.x[0, 1])])
        return dict(
            products=order[available[order]].tolist(),
            excluded=order[~available[order]].tolist(),
        )

    def evaluate(self, b, out):
        if self.node == "demand":
            p = np.array(out.get("forecast", []))
            if p.shape != (32,) or not np.isfinite(p).all() or (p < 0).any():
                return dict(error="schema")
            return dict(
                mae=None if b.y is None else float(np.mean(abs(b.y - p))),
                diagnostic=b.diagnostic.tolist(),
            )
        if self.node == "inventory":
            a = np.array(out["allocation"])
            return dict(
                unfilled=None
                if b.y is None
                else int(np.maximum(0, b.y - b.stock - a).sum()),
                units=int(a.sum()),
                capacity_ok=bool(
                    a.sum() <= 1200 and (a >= 0).all() and (a <= out["request"]).all()
                ),
            )
        return {}


def live(obj, seed, t):
    return batch(
        obj["base"], np.random.default_rng([seed, t, 733]), t, f"live-{seed}-{t}"
    )


def execute(
    obj, b, route, effect=None, branch=False, virtual=False, break_capacity=False
):
    result = {}
    dag = graph()
    for node in nx.topological_sort(dag):
        if branch and node in ("fraud", "churn"):
            continue
        version = route["version"] if node == "demand" else "v1"
        start = time.perf_counter()
        adapter = Retail(obj, node)
        out = {}
        if any(not result[p]["valid"] for p in dag.predecessors(node)):
            metrics = dict(error="blocked")
        elif effect == "timeout" and node == "demand":
            if not virtual:
                cancel = threading.Event()
                task = threading.Thread(target=cancel.wait, args=(2,), daemon=True)
                task.start()
                task.join(1.501)
                cancel.set()
            metrics = dict(error="timeout")
        else:
            out = adapter.predict(
                b, version, {k: v["metrics"] for k, v in result.items()}
            )
            if node == "demand":
                if effect == "forecast_bias":
                    out["forecast"] = (np.array(out["forecast"]) * 0.45).tolist()
                if effect == "malformed":
                    out.pop("forecast")
            if node == "inventory" and break_capacity:
                out["allocation"][0] += 1201
            metrics = adapter.evaluate(b, out)
            if node == "demand" and effect == "benign_shift":
                metrics["diagnostic"] = (b.diagnostic + 4).tolist()
            if node in ("recommend", "support"):
                metrics["inventory_revision"] = route["revision"]
        latency = (time.perf_counter() - start) * 1000
        result[node] = dict(
            id=db.uid(),
            version=version,
            latency_ms=1501
            if virtual and metrics.get("error") == "timeout"
            else latency,
            valid="error" not in metrics,
            metrics=dict(**metrics, **out, batch=b.ref),
            parents=[result[p]["id"] for p in dag.predecessors(node)],
        )
    return result
