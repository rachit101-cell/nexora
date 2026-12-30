"""A provider acknowledgement cannot establish a business outcome."""

from backend import db

from .connectors import check, natural


def inspect(a, op, receipt, reads):
    cp = op["checkpoint"]
    before = cp["before"]
    revision = op["request"]["expected_revision"] + 1
    expected = before["state"] if op["inverse"] else cp["predicted"]
    check(len(reads) == 2)
    if (
        not receipt
        or receipt["revision"] != revision
        or any(x["revision"] != revision for x in reads)
    ):
        return None, "Receipt absent or revision no longer owned"
    if db.dump(reads[0]) != db.dump(reads[1]) or db.dump(receipt) != db.dump(reads[0]):
        return None, "Conflicting independent evidence"
    for x in reads:
        try:
            value = a.metric(x["state"])
            if not natural(value) or value != x["metrics"][cp["metric"]]:
                return None, "Unknown metric"
        except (ValueError, KeyError, TypeError):
            return None, "Unknown metric"
        if x["state"] != expected or (not op["inverse"] and value > cp["target"]):
            return False, "Fresh state missed prediction or target"
        if not a.protected(before, x, op["inverse"]):
            return False, "Protected output mismatch"
    return True, "Two independent observations agree"
