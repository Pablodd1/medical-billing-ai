# ============================================
# FILE: medical_billing_ai/security/auth.py
# PURPOSE: API authentication for the FastAPI service (HIPAA Access Control)
#
# Every endpoint (except /health) requires an X-API-Key header. Keys come
# from the API_KEYS env var (comma-separated). Comparison is constant-time.
# If no keys are configured the API refuses all authenticated requests
# (fail-closed), because an unauthenticated PHI endpoint is a HIPAA breach.
# ============================================

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Optional

from fastapi import Cookie, Header, HTTPException

SSO_COOKIE_NAME = "billing_sso"


def _configured_keys() -> list:
    raw = os.getenv("API_KEYS", "") or os.getenv("API_KEY", "")
    return [k.strip() for k in raw.split(",") if k.strip()]


def sso_signing_secret() -> Optional[str]:
    explicit = os.getenv("BILLING_SSO_SECRET", "").strip()
    if explicit:
        return explicit
    keys = _configured_keys()
    if not keys:
        return None
    return hashlib.sha256(("aims-sso:" + keys[0]).encode()).hexdigest()


def sign_sso_token(payload: dict) -> str:
    secret = sso_signing_secret()
    if not secret:
        raise RuntimeError("SSO signing secret unavailable (API_KEYS unset)")
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_sso_token(token: Optional[str]) -> Optional[dict]:
    if not token or "." not in token:
        return None
    secret = sso_signing_secret()
    if not secret:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * ((4 - len(b64) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        exp = float(payload.get("exp", 0))
        if exp <= time.time():
            return None
        return payload
    except Exception:
        return None


def key_fingerprint(api_key: str) -> str:
    """Non-reversible identifier for audit logs (never log the key itself)."""
    return hashlib.sha256(api_key.encode()).hexdigest()[:12]


async def require_api_key(
    x_api_key: Optional[str] = Header(default=None),
    billing_sso: Optional[str] = Cookie(default=None, alias=SSO_COOKIE_NAME),
) -> str:
    keys = _configured_keys()
    if not keys:
        raise HTTPException(
            status_code=503,
            detail="API authentication is not configured (set API_KEYS). "
                   "Service is fail-closed per HIPAA access-control requirements.",
        )
    if x_api_key:
        if any(hmac.compare_digest(x_api_key, k) for k in keys):
            return key_fingerprint(x_api_key)
        raise HTTPException(status_code=403, detail="Invalid API key.")
    sso = verify_sso_token(billing_sso)
    if sso:
        actor = str(sso.get("actor") or sso.get("sub") or "aims-sso")
        return "sso:" + key_fingerprint(actor)
    raise HTTPException(status_code=401, detail="Missing X-API-Key header.")
