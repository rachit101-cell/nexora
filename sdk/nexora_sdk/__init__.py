"""NEXORA Python client for external, read-only model monitoring."""

import os
import re
import time
import uuid
from typing import Callable, TypeVar
from urllib.parse import urlsplit

import httpx

T = TypeVar("T")


class Client:
    def __init__(
        self,
        run_id: str,
        token: str | None = None,
        base_url: str = "http://127.0.0.1:8000",
        *,
        transport=None,
    ):
        url = urlsplit(base_url)
        if (
            url.username
            or url.password
            or url.query
            or url.fragment
            or not url.hostname
            or url.path not in ("", "/")
            or not (
                url.scheme == "https"
                or (
                    url.scheme == "http"
                    and url.hostname in ("localhost", "127.0.0.1", "::1")
                )
            )
        ):
            raise ValueError("Use a trusted HTTPS server or loopback")
        if not re.fullmatch("[a-f0-9]{20}", run_id):
            raise ValueError("Invalid run ID")
        self.run_id = run_id
        secret = token or os.environ.get("NEXORA_SDK_TOKEN", "")
        if not secret.startswith("nx_"):
            raise ValueError("Missing NEXORA_SDK_TOKEN")
        self.http = httpx.Client(
            base_url=base_url.rstrip("/") + "/api/v1/",
            timeout=15,
            trust_env=False,
            follow_redirects=False,
            transport=transport,
            headers={"Authorization": "Bearer " + secret},
        )

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    def _post(self, path, body, key):
        r = self.http.post(
            path, json=body, headers={"Idempotency-Key": key or uuid.uuid4().hex}
        )
        r.raise_for_status()
        return r.json()

    def register(
        self,
        name: str,
        version: str,
        adapter: str = "external_regressor",
        *,
        key: str | None = None,
    ) -> str:
        return self._post(
            "models",
            dict(run_id=self.run_id, name=name, version=version, adapter=adapter),
            key,
        )["id"]

    def report(
        self,
        integration_id: str,
        *,
        samples: int,
        latency_ms: float,
        error_rate: float,
        key: str | None = None,
    ) -> dict:
        return self._post(
            "telemetry",
            dict(
                run_id=self.run_id,
                integration_id=integration_id,
                samples=samples,
                latency_ms=latency_ms,
                error_rate=error_rate,
            ),
            key,
        )

    def predict(self, model_id: str, *, key: str | None = None, **features) -> dict:
        if model_id not in ("support", "churn", "demand", "fraud"):
            raise ValueError("Unsupported model")
        return self._post(f"runs/{self.run_id}/predict/{model_id}", features, key)

    def observe(
        self, integration_id: str, predict: Callable[[], T], samples: int = 1
    ) -> T:
        """Run a local callable. Keep its inputs, outputs and exception details local."""
        import warnings

        start = time.perf_counter()
        failed = True
        try:
            value = predict()
            failed = False
            return value
        finally:
            try:
                self.report(
                    integration_id,
                    samples=samples,
                    latency_ms=(time.perf_counter() - start) * 1000,
                    error_rate=float(failed),
                )
            except (httpx.HTTPError, ValueError):
                warnings.warn("NEXORA telemetry unavailable", RuntimeWarning)
