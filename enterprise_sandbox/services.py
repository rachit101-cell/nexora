"""Independent customer history and read-only availability tools."""

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

FEATURES = ["inactive_days", "orders_90d", "tickets_90d"]


def activity(rng, n):
    return np.column_stack(
        [rng.integers(0, 91, n), rng.poisson(5, n), rng.poisson(1, n)]
    )


def train_churn(seed):
    rng = np.random.default_rng([seed, 919])
    x = activity(rng, 3200)
    logits = -2.1 + 0.052 * x[:, 0] - 0.29 * x[:, 1] + 0.51 * x[:, 2]
    y = rng.binomial(1, 1 / (1 + np.exp(-logits)))
    model = make_pipeline(StandardScaler(), LogisticRegression(random_state=seed)).fit(
        x[:2400], y[:2400]
    )
    auc = roc_auc_score(y[2400:], model.predict_proba(x[2400:])[:, 1])
    return model, dict(
        features=FEATURES,
        training_rows=2400,
        holdout_rows=800,
        roc_auc=float(auc),
        target="synthetic churn within 30 days",
    )


def churn_window(obj, ref):
    parts = [int(x) for x in ref.split("-") if x.isdigit()]
    x = activity(np.random.default_rng([obj["meta"]["seed"], 612, *parts]), 32)
    risks = obj["churn"].predict_proba(x)[:, 1]
    return dict(
        probabilities=risks.tolist(),
        mean_risk=float(risks.mean()),
        high_risk=int((risks >= 0.7).sum()),
        profiles=len(x),
        roc_auc=obj["meta"]["churn"]["roc_auc"],
    )


def lookup_availability(inventory, sku):
    if not 0 <= sku < 32:
        raise ValueError("Invalid SKU")
    surplus = (
        inventory["stock"][sku]
        + inventory["allocation"][sku]
        - inventory["reservations"][sku]
    )
    return dict(sku=sku, available=surplus > 0, units=max(0, int(surplus)))


def support_window(inv):
    rows = [lookup_availability(inv, k) for k in range(32)]
    return dict(
        tool="lookup_availability",
        mode="local",
        available_skus=[x["sku"] for x in rows if x["available"]],
        surplus=[x["units"] for x in rows],
    )
