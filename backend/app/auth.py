from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hmac
import os
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5

import jwt
from fastapi import Header, HTTPException
from jwt import PyJWKClient


LOCAL_TENANT_ID = "00000000-0000-0000-0000-000000000001"
LOCAL_TOKEN_ISSUER = "sysnet-mail-monitor-local"
LOCAL_TOKEN_AUDIENCE = "sysnet-mail-monitor-api"
LOCAL_TOKEN_LIFETIME = timedelta(hours=8)


@dataclass(frozen=True)
class EntraSettings:
    tenant_id: str
    audience: str
    required_scope: str

    @property
    def issuer(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}/v2.0"

    @property
    def jwks_uri(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}/discovery/v2.0/keys"


@dataclass(frozen=True)
class LocalAuthSettings:
    username: str
    password: str
    signing_key: str
    display_name: str


def get_auth_mode() -> str:
    mode = os.getenv("AUTH_MODE", "entra").strip().lower()
    if mode not in {"entra", "local"}:
        raise RuntimeError("AUTH_MODE must be 'entra' or 'local'.")
    if mode == "local" and os.getenv("APP_ENV", "development").strip().lower() != "development":
        raise RuntimeError("Local authentication is only available when APP_ENV=development.")
    return mode


def get_local_auth_settings() -> LocalAuthSettings:
    if get_auth_mode() != "local":
        raise RuntimeError("Local authentication is not enabled.")
    username = os.getenv("LOCAL_AUTH_USERNAME", "").strip()
    password = os.getenv("LOCAL_AUTH_PASSWORD", "")
    signing_key = os.getenv("LOCAL_AUTH_SIGNING_KEY", "")
    display_name = os.getenv("LOCAL_AUTH_DISPLAY_NAME", "Local Development Operator").strip()
    if not username or not password or not signing_key:
        raise RuntimeError(
            "LOCAL_AUTH_USERNAME, LOCAL_AUTH_PASSWORD, and LOCAL_AUTH_SIGNING_KEY are required in local auth mode."
        )
    if len(signing_key.encode("utf-8")) < 32:
        raise RuntimeError("LOCAL_AUTH_SIGNING_KEY must be at least 32 bytes.")
    if not display_name:
        raise RuntimeError("LOCAL_AUTH_DISPLAY_NAME cannot be empty.")
    return LocalAuthSettings(username, password, signing_key, display_name)


def get_entra_settings() -> EntraSettings | None:
    tenant_id = os.getenv("ENTRA_TENANT_ID", "").strip()
    audience = os.getenv("ENTRA_API_AUDIENCE", "").strip()
    if not tenant_id and not audience:
        return None
    if not tenant_id or not audience:
        raise RuntimeError("ENTRA_TENANT_ID and ENTRA_API_AUDIENCE must both be configured.")
    try:
        tenant_id = str(UUID(tenant_id))
    except ValueError as error:
        raise RuntimeError("ENTRA_TENANT_ID must be a Microsoft Entra tenant UUID.") from error
    required_scope = os.getenv("ENTRA_API_SCOPE", "access_as_user").strip()
    if not required_scope:
        raise RuntimeError("ENTRA_API_SCOPE must name the delegated API scope.")
    return EntraSettings(
        tenant_id=tenant_id,
        audience=audience,
        required_scope=required_scope,
    )


@lru_cache(maxsize=8)
def _jwks_client(jwks_uri: str) -> PyJWKClient:
    return PyJWKClient(jwks_uri, cache_keys=True, timeout=5)


def _unauthorized(detail: str = "A valid Microsoft Entra access token is required.") -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def issue_local_access_token(username: str, password: str) -> dict:
    settings = get_local_auth_settings()
    if not hmac.compare_digest(username.strip().casefold(), settings.username.casefold()) or not hmac.compare_digest(
        password, settings.password
    ):
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    now = datetime.now(timezone.utc)
    user_id = str(uuid5(NAMESPACE_URL, f"sysnet-mail-monitor-local:{settings.username.casefold()}"))
    claims = {
        "iss": LOCAL_TOKEN_ISSUER,
        "aud": LOCAL_TOKEN_AUDIENCE,
        "iat": now,
        "nbf": now,
        "exp": now + LOCAL_TOKEN_LIFETIME,
        "tid": LOCAL_TENANT_ID,
        "oid": user_id,
        "sub": user_id,
        "ver": "2.0",
        "scp": "access_as_user",
        "groups": [],
        "auth_mode": "local",
        "preferred_username": settings.username,
        "name": settings.display_name,
    }
    return {
        "accessToken": jwt.encode(claims, settings.signing_key, algorithm="HS256"),
        "tokenType": "Bearer",
        "expiresIn": int(LOCAL_TOKEN_LIFETIME.total_seconds()),
        "user": {
            "id": user_id,
            "username": settings.username,
            "name": settings.display_name,
        },
    }


def _get_local_current_user(token: str) -> dict:
    settings = get_local_auth_settings()
    try:
        claims = jwt.decode(
            token,
            settings.signing_key,
            algorithms=["HS256"],
            audience=LOCAL_TOKEN_AUDIENCE,
            issuer=LOCAL_TOKEN_ISSUER,
            options={"require": ["exp", "iat", "nbf", "oid", "tid", "scp", "ver", "auth_mode"]},
        )
    except jwt.InvalidTokenError as error:
        raise _unauthorized("The local development access token is invalid or expired.") from error

    expected_user_id = str(uuid5(NAMESPACE_URL, f"sysnet-mail-monitor-local:{settings.username.casefold()}"))
    if (
        claims.get("auth_mode") != "local"
        or claims.get("tid") != LOCAL_TENANT_ID
        or claims.get("oid") != expected_user_id
        or claims.get("sub") != expected_user_id
        or claims.get("scp") != "access_as_user"
        or claims.get("ver") != "2.0"
    ):
        raise _unauthorized("The local development access token is invalid or expired.")
    claims["groups"] = []
    return claims


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
) -> dict:
    mode = get_auth_mode()
    if mode == "local":
        if not authorization:
            raise _unauthorized("A local development access token is required.")
        scheme, separator, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not token.strip():
            raise _unauthorized("A local development access token is required.")
        return _get_local_current_user(token.strip())

    settings = get_entra_settings()
    if settings is None:
        raise HTTPException(
            status_code=503,
            detail="Microsoft Entra API authentication is not configured.",
        )
    if not authorization:
        raise _unauthorized()
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token.strip():
        raise _unauthorized()

    try:
        signing_key = _jwks_client(settings.jwks_uri).get_signing_key_from_jwt(token.strip())
        claims = jwt.decode(
            token.strip(),
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.audience,
            issuer=settings.issuer,
            options={"require": ["exp", "iat", "nbf", "oid", "tid", "scp", "ver"]},
        )
    except jwt.PyJWKClientError as error:
        raise HTTPException(
            status_code=503,
            detail="Microsoft Entra signing keys could not be retrieved.",
        ) from error
    except jwt.InvalidTokenError as error:
        raise _unauthorized("The Microsoft Entra access token is invalid or expired.") from error

    if claims.get("tid") != settings.tenant_id or claims.get("ver") != "2.0":
        raise _unauthorized("The access token was not issued by the configured Entra tenant.")
    scopes = claims.get("scp")
    if not isinstance(scopes, str) or settings.required_scope not in scopes.split():
        raise HTTPException(status_code=403, detail="The access token does not include the required API scope.")
    try:
        claims["oid"] = str(UUID(claims["oid"]))
        claims["tid"] = str(UUID(claims["tid"]))
    except (ValueError, TypeError) as error:
        raise _unauthorized()
    group_ids = claims.get("groups", [])
    if group_ids is None:
        group_ids = []
    if not isinstance(group_ids, list):
        raise _unauthorized()
    try:
        claims["groups"] = [str(UUID(group_id)) for group_id in group_ids]
    except (ValueError, TypeError) as error:
        raise _unauthorized() from error
    return claims


def audit_actor(user: dict) -> str:
    actor = user.get("preferred_username") or user.get("name") or user["oid"]
    return str(actor)[:200]
