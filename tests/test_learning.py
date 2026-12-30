import pytest

from backend import agents, db, executor, learning
from tests.test_agents import incident


def test_memory(e, fleet, retail):
    with db.tx(e) as d:
        r = db.create_run(d, 40)["id"]
    for n in range(3):
        i = incident(e, fleet, r)
        a = agents.coordinate(e, fleet, i["id"], True)
        assert executor.apply(e, i["id"])
        executor.reconcile(e, fleet, i["id"], True, broken=n == 0)
        with db.tx(e) as d:
            inc, run, dec, action = executor.context(d, i["id"])
            assert not learning.learn(d, inc, dec, action, 1)
            print(
                a,
                dec["selected"],
                [
                    (x["strategy"], x["score"], x["trials"])
                    for x in dec["candidates"][:-1]
                ],
            )
            assert dec["selected"] == (
                "switch_version" if n == 0 else "restore_checkpoint"
            )
            assert sum(x["trials"] for x in dec["candidates"][:-1]) == n
            assert (
                agents.bucket(dict(run, policy_version="2"), i, "v1")
                != dec["score"]["bucket"]
            )
            assert (
                agents.bucket(dict(run, mode="fixed"), i, "v1")
                != dec["score"]["bucket"]
            )
            r = db.create_run(d, 40)["id"]
        e.dispose()
    with db.tx(e) as d:
        assert d.one("select * from patterns")["evidence"]["count"] == 3
        assert d.rows(
            "select strategy,successes,trials from strategy_stats order by strategy"
        ) == d.rows(
            "select strategy,sum(reward) successes,count(*) trials from outcomes group by strategy order by strategy"
        )


@pytest.mark.parametrize("verdict", ["approve", "reject"])
def test_review(e, fleet, retail, client, verdict):
    with db.tx(e) as d:
        d.sql("update runs set review=1")
    i = incident(e, fleet, retail)
    agents.coordinate(e, fleet, i["id"], True)
    with db.tx(e) as d:
        item = d.one("select * from approvals")
    client.get("/api/v1/session?role=reviewer")
    path = f"/api/v1/runs/{retail}/approvals/{item['id']}"
    assert (
        client.post(path, json=dict(verdict=verdict, expected_revision=1)).status_code
        == 409
    )
    body = dict(verdict=verdict, expected_revision=item["revision"])
    res = client.post(path, json=body)
    assert res.is_success, res.text
    assert (
        client.post(
            path, json=body, headers={"Idempotency-Key": "different"}
        ).status_code
        == 409
    )
    assert bool(executor.apply(e, i["id"])) == (verdict == "approve")
    with db.tx(e) as d:
        assert not d.rows("select * from outcomes")
