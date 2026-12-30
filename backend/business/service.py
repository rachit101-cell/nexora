"""Worker-private authenticated HTTP sandbox. No published port or fixed secret."""

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend import db

from . import connection
from .connectors import SaaS, Stale, record

lock = threading.Lock()


def endpoint(e, cid):
    with lock:
        if not hasattr(e, "biz_http"):
            token = secrets.token_urlsafe(32)

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def respond(self, status, data):
                    raw = db.dump(data).encode()
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(raw)

                def handle_request(self):
                    if not secrets.compare_digest(
                        self.headers.get("Authorization", ""), "Bearer " + token
                    ):
                        return self.respond(403, {})
                    try:
                        _, key, domain, path = self.path.split("/", 3)
                        if domain != "saas":
                            raise ValueError
                        with db.tx(e) as d:
                            c = connection(d, key)
                            if c["alias"] != "saas":
                                raise ValueError
                            adapter = SaaS(e, c)
                            if self.command == "GET":
                                if path == "catalog":
                                    return self.respond(200, adapter.catalog)
                                if path == "snapshot":
                                    return self.respond(200, adapter.local(d))
                                if path.startswith("receipts/"):
                                    row = d.one(
                                        "select result_json from biz_receipts where cid=? and op=?",
                                        key,
                                        path.split("/")[1],
                                    )
                                    return (
                                        self.respond(200, row["result"])
                                        if row
                                        else self.respond(404, {})
                                    )
                                raise ValueError
                        n = int(self.headers.get("Content-Length", "0"))
                        if path != "act" or not 0 < n <= 2048:
                            raise ValueError
                        return self.respond(
                            200, record(adapter, json.loads(self.rfile.read(n)))
                        )
                    except Stale:
                        return self.respond(409, {})
                    except Exception:
                        return self.respond(422, {})

                do_GET = do_POST = handle_request

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            e.biz_http = server, token
            threading.Thread(target=server.serve_forever, daemon=True).start()
        server, token = e.biz_http
        return f"http://127.0.0.1:{server.server_port}/{cid}/saas", {
            "Authorization": "Bearer " + token
        }
