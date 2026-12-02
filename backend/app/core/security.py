"""Token verification for development tokens and OIDC (Keycloak-compatible)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from jwt import PyJWKClient

from app.core.config import get_settings
from app.core.errors import AuthenticationError


@dataclass(frozen=True)
class TokenClaims:
    subject: str
    email: str | None
    issuer: str
    audience: str
    auth_method: str
    claims: dict[str, Any]


class TokenVerifier:
    def __init__(self) -> None:
        self.settings = get_settings()

    def verify(self, token: str) -> TokenClaims:
        settings = self.settings
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthenticationError("Malformed access token.") from exc

        alg = header.get("alg", "")
        if settings.auth_mode == "oidc":
            claims = self._verify_oidc(token, alg)
            method = "oidc"
        else:
            if not settings.allow_dev_auth:
                raise AuthenticationError("Development authentication is disabled.")
            if alg != "HS256":
                raise AuthenticationError("Unexpected signing algorithm for development tokens.")
            claims = self._decode(
                token,
                key=settings.dev_auth_secret,
                algorithms=["HS256"],
                issuer=settings.dev_issuer,
                audience=settings.dev_audience,
            )
            method = "dev"

        subject = str(claims.get("sub") or "")
        if not subject:
            raise AuthenticationError("Access token has no subject claim.")
        return TokenClaims(
            subject=subject,
            email=claims.get("email"),
            issuer=str(claims.get("iss", "")),
            audience=str(claims.get("aud", "")),
            auth_method=method,
            claims=claims,
        )

    def _verify_oidc(self, token: str, alg: str) -> dict[str, Any]:
        settings = self.settings
        if not settings.oidc_issuer:
            raise AuthenticationError("OIDC issuer is not configured.")
        if alg.lower() not in {"rs256", "rs384", "rs512", "es256"}:
            raise AuthenticationError("Unsupported token signing algorithm.")
        try:
            key = self._jwks_client(settings.oidc_issuer).get_signing_key_from_jwt(token)
        except Exception as exc:  # network / key errors must not leak detail
            raise AuthenticationError("Unable to validate token signature.") from exc
        return self._decode(
            token,
            key=key.key,
            algorithms=[alg],
            issuer=settings.oidc_issuer,
            audience=settings.oidc_audience,
        )

    @staticmethod
    def _decode(token: str, *, key: Any, algorithms: list[str], issuer: str, audience: str) -> dict[str, Any]:
        try:
            return jwt.decode(
                token,
                key,
                algorithms=algorithms,
                issuer=issuer,
                audience=audience,
                options={"require": ["exp", "iat", "sub"], "verify_iss": True, "verify_aud": True},
                leeway=10,
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthenticationError("Access token has expired.") from exc
        except jwt.InvalidAudienceError as exc:
            raise AuthenticationError("Access token audience is invalid.") from exc
        except jwt.InvalidIssuerError as exc:
            raise AuthenticationError("Access token issuer is invalid.") from exc
        except jwt.PyJWTError as exc:
            raise AuthenticationError("Access token is invalid.") from exc

    @lru_cache(maxsize=4)
    def _jwks_client(self, issuer: str) -> PyJWKClient:
        return PyJWKClient(f"{issuer.rstrip('/')}/.well-known/jwks.json", cache_keys=True)


@lru_cache
def get_verifier() -> TokenVerifier:
    return TokenVerifier()


def issue_dev_token(
    *,
    user_id: uuid.UUID,
    email: str,
    ttl_seconds: int | None = None,
) -> tuple[str, int]:
    """Issue a short-lived development token. Disabled unless ALLOW_DEV_AUTH."""
    settings = get_settings()
    if not settings.allow_dev_auth or settings.auth_mode != "dev":
        raise AuthenticationError("Development token issuance is disabled.")
    import time

    ttl = ttl_seconds or settings.dev_token_ttl_seconds
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "email": email,
        "iss": settings.dev_issuer,
        "aud": settings.dev_audience,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, settings.dev_auth_secret, algorithm="HS256"), ttl
