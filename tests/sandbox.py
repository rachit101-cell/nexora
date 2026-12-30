"""Loopback-only, volatile synthetic business service. Do not deploy."""
import json
import re
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from copy import deepcopy

FIX = Path(__file__).resolve().parents[1] / "contracts"


class Conflict(Exception):
    pass


class Business:
    def __init__(self, name):
        if name not in ("retail", "saas"):
            raise ValueError("unknown domain")
        self.catalog = json.loads((FIX / ("business-" + name + ".json")).read_text())
        self.data = self.catalog.pop("initial")
        self.revision = 1
        self.receipts = {}

    def snapshot(self):
        d = self.data
        b = self.catalog["bounds"]
        if self.catalog["domain"] == "retail":
            m = {"shortage": max(0, d["forecast"] - d["shelf"])}
        else:
            m = {"backlog_growth": max(0, d["arrival_rate"] - d["workers"] * b["jobs_per_worker"])}
        return {"revision": self.revision, "state": dict(d), "metrics": m}

    def act(self, req):
        if not isinstance(req, dict) or set(req) != {"operation_id","expected_revision","tool","amount"}:
            raise ValueError("fields")
        key, rev, tool, n = (req[k] for k in ("operation_id","expected_revision","tool","amount"))
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key):
            raise ValueError("key")
        b = self.catalog["bounds"]
        if type(rev) is not int or type(n) is not int or not 1 <= n <= b["max_move"]:
            raise ValueError("quantity or revision")
        if not isinstance(tool, str) or tool not in self.catalog["tools"]:
            raise ValueError("tool")
        if key in self.receipts:
            old, result = self.receipts[key]
            if req != old:
                raise Conflict("key reused")
            return deepcopy(result)
        if rev != self.revision:
            raise Conflict("stale state")
        d = dict(self.data)
        if tool in ("allocate", "release"):
            move = n if tool == "allocate" else -n
            d["shelf"] += move
            d["reserve"] -= move
            if d["reserve"] < b["reserve_min"] or d["shelf"] < 0:
                raise ValueError("stock")
        else:
            d["workers"] += n if tool == "scale_up" else -n
            if not 1 <= d["workers"] <= b["max_workers"]:
                raise ValueError("worker limit")
        self.data = d
        self.revision += 1
        result = self.snapshot()
        self.receipts[key] = deepcopy(req), deepcopy(result)
        return result


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parts = self.path.strip("/").split("/")
        b = self.server.businesses.get(parts[0])
        if b and parts[1:] == ["catalog"]:
            return self.reply(200, b.catalog)
        if b and parts[1:] == ["snapshot"]:
            return self.reply(200, b.snapshot())
        if b and len(parts) == 3 and parts[1] == "receipts" and parts[2] in b.receipts:
            return self.reply(200, b.receipts[parts[2]][1])
        self.reply(404, {"error":"missing"})

    def do_POST(self):
        parts = self.path.strip("/").split("/")
        b = self.server.businesses.get(parts[0])
        if not b or parts[1:] != ["act"]:
            return self.reply(404, {"error":"missing"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 4096:
                raise ValueError("size")
            out = b.act(json.loads(self.rfile.read(size)))
        except Conflict as e:
            return self.reply(409, {"error":str(e)})
        except (ValueError, RecursionError):
            return self.reply(422, {"error":"invalid input"})
        self.reply(200, out)


def serve(port=8765):
    server = HTTPServer(("127.0.0.1",port), Handler)
    server.businesses = {d:Business(d) for d in ("retail","saas")}
    return server


if __name__ == "__main__":
    with serve() as server:
        print("Synthetic fixtures at http://127.0.0.1:8765")
        server.serve_forever()
