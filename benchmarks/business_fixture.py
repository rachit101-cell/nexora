"""Synthetic workload that retries 20 jobs at exactly three workers. Test only."""

from backend import db
from backend.business.connectors import SaaS


class RetryLoad(SaaS):
    def dispatch(self, req):
        result = super().dispatch(req)
        state = result["state"]
        if state["workers"] not in (2, 3):
            return result
        state["arrival_rate"] += 20 if state["workers"] == 3 else -20
        result["metrics"] = {"backlog_growth": self.metric(state)}
        with db.tx(self.e, True) as d:
            d.sql(
                "update biz_state set data_json=? where cid=? and revision=?",
                db.dump(state),
                self.cid,
                result["revision"],
            )
            d.sql(
                "update biz_receipts set result_json=? where cid=? and op=?",
                db.dump(result),
                self.cid,
                req["operation_id"],
            )
        return result
