"""Connect a separate fitted scikit-learn model without uploading its artifacts."""

import sys

from sklearn.linear_model import LinearRegression

from sdk import Client

run = sys.argv[1]
url = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000"
model = LinearRegression().fit([[1], [2], [3], [4]], [4, 7, 10, 13])
with Client(run, base_url=url) as client:
    adapter = client.register("local-orders", "v1")
    values = client.observe(adapter, lambda: model.predict([[5], [6]]), samples=2)
    print("Local predictions", values.tolist())
    print("Recorded integration", adapter)
    print(
        "Churn", client.predict("churn", inactive_days=47, orders_90d=3, tickets_90d=2)
    )
    print("Support", client.predict("support", sku=3))
