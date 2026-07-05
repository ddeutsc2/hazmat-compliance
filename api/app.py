"""FastAPI application (M6) — thin HTTP layer over the pure core.

- Fail-closed startup (NFR §6): every edition bundle checksum-verifies and
  passes conformance at load, or the app refuses to construct. No degraded mode.
- Static bearer auth behind the pluggable adapter (api.auth, NFR §4 stage 1).
- Request limits (NFR §5) + per-principal rate limiting (429 + Retry-After).
- Edition pinning: request `hmrEdition` absent → latest served; present and
  served → that bundle; present and NOT served → 400 EDITION_NOT_AVAILABLE
  listing served editions (never a silent fallback).
- Logging (NFR §7): digest/edition/version/status/finding codes/timing only —
  request payloads are never logged; the only address components the engine
  even reads (country/state/postal) are non-PII, and none are logged here.

Run locally:
    HAZMAT_API_TOKENS="demo-token:demo" uvicorn api.app:app --port 8080
"""

from __future__ import annotations

import logging
import os
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api.auth import AuthAdapter, Principal, StaticTokenAuth
from engine.bundle import EditionBundle, load_bundle
from engine.evaluate import InputErrorsFailure, evaluate
from engine.versions import ENGINE_VERSION, MATCHER_VERSION
from classifier.classify import classify
from models import (
    ClassifyRequest,
    ClassifyResponse,
    InputError,
    InputErrorResponse,
    ValidateRequest,
    ValidateResponse,
)

log = logging.getLogger("hazmat.api")

REPO = Path(__file__).resolve().parent.parent
DEFAULT_EDITIONS_DIR = REPO / "data" / "editions"

# NFR §5 request limits
MAX_PACKAGES = 50
MAX_ITEMS_PER_PACKAGE = 200
MAX_DESCRIPTION_CHARS = 2000
MAX_BODY_BYTES = 2 * 1024 * 1024
DEFAULT_RATE_LIMIT_PER_MINUTE = 120


class RateLimiter:
    """Fixed-window per-principal limiter — deliberately simple for v1."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._windows: dict[tuple[str, int], int] = defaultdict(int)

    def allow(self, principal: str, now: float | None = None) -> tuple[bool, int]:
        now = now if now is not None else time.time()
        window = int(now // 60)
        key = (principal, window)
        self._windows[key] += 1
        # drop old windows opportunistically
        for k in [k for k in self._windows if k[1] < window - 1]:
            del self._windows[k]
        if self._windows[key] > self.per_minute:
            return False, 60 - int(now % 60)
        return True, 0


def _tokens_from_env() -> dict[str, str]:
    """HAZMAT_API_TOKENS="token1:label1,token2:label2" """
    raw = os.environ.get("HAZMAT_API_TOKENS", "")
    tokens = {}
    for pair in raw.split(","):
        pair = pair.strip()
        if not pair:
            continue
        token, _, label = pair.partition(":")
        tokens[token] = label or "default"
    return tokens


def _error_response(status: int, errors: list[InputError],
                    hmr_edition: Optional[str]) -> JSONResponse:
    body = InputErrorResponse(errors=errors, hmr_edition=hmr_edition)
    return JSONResponse(status_code=status, content=body.to_wire())


def create_app(editions_dir: str | Path = DEFAULT_EDITIONS_DIR,
               auth: AuthAdapter | None = None,
               rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE) -> FastAPI:
    editions_dir = Path(editions_dir)

    # ---- fail-closed startup: load + verify every edition, or refuse to serve
    bundles: dict[str, EditionBundle] = {}
    for manifest in sorted(editions_dir.glob("*/manifest.json")):
        bundle = load_bundle(manifest.parent)  # raises BundleIntegrityError → no app
        bundles[bundle.edition_id] = bundle
    if not bundles:
        raise RuntimeError(f"no edition bundles under {editions_dir}; run compiler.compile")
    latest_edition = max(bundles)  # editionIds sort chronologically (49CFR-YYYY-MM-DD)

    if auth is None:
        auth = StaticTokenAuth(_tokens_from_env())
    limiter = RateLimiter(rate_limit_per_minute)

    app = FastAPI(
        title="Hazmat Validation API",
        version=ENGINE_VERSION,
        description=("49 CFR hazardous-materials package validation and classification. "
                     "Decision-support output; the shipper of record retains "
                     "responsibility under 49 CFR 171.2."),
    )
    app.state.bundles = bundles
    app.state.latest_edition = latest_edition

    # ---- middleware: body size, auth, rate limit ------------------------------
    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            length = request.headers.get("content-length")
            if length and int(length) > MAX_BODY_BYTES:
                return JSONResponse(status_code=413, content={
                    "status": "input_error",
                    "errors": [{"code": "SCHEMA_VALIDATION_FAILED",
                                "message": f"Request body exceeds {MAX_BODY_BYTES} bytes."}]})
            principal = auth.authenticate(request.headers.get("authorization"))
            if principal is None:
                return JSONResponse(status_code=401, content={
                    "status": "unauthorized",
                    "message": "Missing or invalid bearer token."})
            allowed, retry_after = limiter.allow(principal.name)
            if not allowed:
                return JSONResponse(status_code=429,
                                    headers={"Retry-After": str(retry_after)},
                                    content={"status": "rate_limited",
                                             "message": "Rate limit exceeded."})
            request.state.principal = principal
        return await call_next(request)

    # ---- 422 → contract 400 envelope ------------------------------------------
    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        errors = [InputError(
            code="SCHEMA_VALIDATION_FAILED",
            field_path=".".join(str(p) for p in e.get("loc", []) if p != "body"),
            message=e.get("msg", "invalid"),
        ) for e in exc.errors()[:20]]
        return _error_response(400, errors, None)

    # ---- edition selection ------------------------------------------------------
    def _select_bundle(requested: Optional[str]) -> EditionBundle | JSONResponse:
        if requested is None:
            return bundles[latest_edition]
        if requested in bundles:
            return bundles[requested]
        err = InputError(
            code="EDITION_NOT_AVAILABLE",
            field_path="hmrEdition",
            message=f"Edition '{requested}' is not served by this instance.",
            received=requested,
            served_editions=sorted(bundles),
        )
        return _error_response(400, [err], latest_edition)

    def _log(endpoint: str, principal: Principal, status: str, ms: float,
             edition: str, digest: str = "-", codes: list[str] | None = None):
        # NFR §7: no payload logging, ever.
        log.info("%s principal=%s status=%s codes=%s digest=%s edition=%s engine=%s ms=%.1f",
                 endpoint, principal.name, status, ",".join(codes or []) or "-",
                 digest, edition, ENGINE_VERSION, ms)

    # ---- endpoints ----------------------------------------------------------------
    @app.post("/api/v1/hazmat/validate", response_model=ValidateResponse,
              response_model_exclude_unset=True,
              responses={400: {"model": InputErrorResponse}})
    async def validate(request: Request, body: ValidateRequest):
        t0 = time.perf_counter()
        principal: Principal = request.state.principal
        # NFR §5 structural limits
        limit_errors = []
        if len(body.packages) > MAX_PACKAGES:
            limit_errors.append(InputError(
                code="SCHEMA_VALIDATION_FAILED", field_path="packages",
                message=f"At most {MAX_PACKAGES} packages per request."))
        for i, p in enumerate(body.packages):
            if len(p.order_item_quantities) > MAX_ITEMS_PER_PACKAGE:
                limit_errors.append(InputError(
                    code="SCHEMA_VALIDATION_FAILED",
                    field_path=f"packages[{i}].orderItemQuantities",
                    message=f"At most {MAX_ITEMS_PER_PACKAGE} order items per package."))
        if limit_errors:
            return _error_response(400, limit_errors, latest_edition)

        selected = _select_bundle(body.hmr_edition)
        if isinstance(selected, JSONResponse):
            return selected
        others = [b for eid, b in bundles.items() if eid != selected.edition_id]
        try:
            resp = evaluate(
                body, selected, other_editions=others,
                evaluated_at=datetime.now(timezone.utc).replace(microsecond=0)
                .isoformat().replace("+00:00", "Z"))
        except InputErrorsFailure as f:
            _log("validate", principal, "input_error",
                 (time.perf_counter() - t0) * 1000, selected.edition_id,
                 codes=[e.code for e in f.errors])
            return _error_response(400, f.errors, selected.edition_id)
        codes = sorted({fnd["code"] for pkg in resp.packages
                        for fnd in (pkg.violations + pkg.warnings)
                        for fnd in [fnd.to_wire()]})
        _log("validate", principal, resp.status, (time.perf_counter() - t0) * 1000,
             selected.edition_id, resp.validation_digest, codes)
        return JSONResponse(content=resp.to_wire())

    @app.post("/api/v1/hazmat/classify", response_model=ClassifyResponse,
              response_model_exclude_unset=True,
              responses={400: {"model": InputErrorResponse}})
    async def classify_endpoint(request: Request, body: ClassifyRequest):
        t0 = time.perf_counter()
        principal: Principal = request.state.principal
        if len(body.material_description or "") > MAX_DESCRIPTION_CHARS:
            return _error_response(400, [InputError(
                code="SCHEMA_VALIDATION_FAILED", field_path="materialDescription",
                message=f"materialDescription exceeds {MAX_DESCRIPTION_CHARS} characters.")],
                latest_edition)
        selected = _select_bundle(body.hmr_edition)
        if isinstance(selected, JSONResponse):
            return selected
        resp = classify(body, selected, matcher_version=MATCHER_VERSION)
        _log("classify", principal, resp.match_status or "-",
             (time.perf_counter() - t0) * 1000, selected.edition_id)
        return JSONResponse(content=resp.to_wire())

    @app.get("/healthz")
    async def healthz():
        """Readiness: only true once every bundle loaded + verified (which is a
        construction-time guarantee — a corrupted bundle means no app at all)."""
        return {"status": "ok", "servedEditions": sorted(bundles),
                "engineVersion": ENGINE_VERSION, "matcherVersion": MATCHER_VERSION}

    return app


# uvicorn api.app:app
try:  # pragma: no cover — import-time convenience for `uvicorn api.app:app`
    app = create_app()
except Exception:  # noqa: BLE001 — tests construct apps explicitly via create_app
    app = None  # type: ignore[assignment]
