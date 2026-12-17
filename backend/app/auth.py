from dataclasses import dataclass
from functools import lru_cache
import os
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Header, HTTPException
from jwt import PyJWKClient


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


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
) -> dict:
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
