"""Single-instance, temporary judge workspace for the Render free tier."""

import base64
import os
import threading
import logging
from urllib.parse import urlsplit


def credentials(origin, secret):
    url = urlsplit(origin)
    password = os.environ.get("JUDGE_PASSWORD", "")
    if (not url.hostname or origin != "https://" + url.hostname
            or len(password) < 24 or password == secret or not password.isascii()
            or not password.isprintable() or password.strip() != password):
        raise RuntimeError("Configure a valid HTTPS origin and a separate random judge password")
    return b"Basic " + base64.b64encode(("judge:" + password).encode())


def mount_ui(app):
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    from backend import db

    web = db.ROOT / "web"
    app.mount("/_next", StaticFiles(directory=web / "_next", check_dir=False))

    def dashboard():
        return FileResponse(web / "index.html")

    for path in ("", "lab", "fleet", "incidents", "incidents/{incident_id}",
                 "business", "present", "memory", "benchmarks", "governance"):
        app.add_api_route("/" + path, dashboard, methods=["GET"], include_in_schema=False)


def main():
    import uvicorn

    if os.getenv("APP_ENV") != "judge":
        raise RuntimeError("Judge entrypoint requires APP_ENV=judge")
    os.environ["ORIGIN"] = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")
    os.environ["PLANNER_MODE"] = "rules"
    os.environ["GEMINI_API_KEY"] = ""

    from backend.main import app
    from backend.worker import loop

    def supervise():
        try:
            loop()
        except Exception:
            logging.exception("Background worker failed")
            os._exit(1)

    threading.Thread(target=supervise, name="coordinator", daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "10000")),
                access_log=False, timeout_graceful_shutdown=5)


if __name__ == "__main__":
    main()
