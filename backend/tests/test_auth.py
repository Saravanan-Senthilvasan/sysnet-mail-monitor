import os
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from backend.app import auth


TENANT_ID = "11111111-2222-3333-4444-555555555555"
API_AUDIENCE = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
ISSUER = f"https://login.microsoftonline.com/{TENANT_ID}/v2.0"


class FakeSigningKey:
    def __init__(self, key):
        self.key = key


class FakeJwksClient:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, _token):
        return FakeSigningKey(self.key)


class EntraAuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.public_key = cls.private_key.public_key()

    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "APP_ENV": "development",
            "AUTH_MODE": "entra",
            "ENTRA_TENANT_ID": TENANT_ID,
            "ENTRA_API_AUDIENCE": API_AUDIENCE,
            "ENTRA_API_SCOPE": "access_as_user",
        })
        self.environment.start()
        self.jwks = patch.object(
            auth,
            "_jwks_client",
            return_value=FakeJwksClient(self.public_key),
        )
        self.jwks.start()

    def tearDown(self):
        self.jwks.stop()
        self.environment.stop()

    def token(self, **overrides):
        now = datetime.now(timezone.utc)
        claims = {
            "aud": API_AUDIENCE,
            "iss": ISSUER,
            "tid": TENANT_ID,
            "oid": str(uuid4()),
            "ver": "2.0",
            "scp": "access_as_user",
            "iat": now,
            "nbf": now - timedelta(seconds=5),
            "exp": now + timedelta(minutes=5),
            "preferred_username": "operator@example.com",
        }
        claims.update(overrides)
        return jwt.encode(claims, self.private_key, algorithm="RS256", headers={"kid": "test-key"})

    def test_accepts_valid_token_and_operator_role(self):
        user = auth.get_current_user(f"Bearer {self.token()}")

        self.assertEqual(user["preferred_username"], "operator@example.com")
        self.assertEqual(auth.audit_actor(user), "operator@example.com")

    def test_rejects_missing_bearer_token(self):
        with self.assertRaises(HTTPException) as raised:
            auth.get_current_user(None)

        self.assertEqual(raised.exception.status_code, 401)

    def test_rejects_token_for_another_audience(self):
        with self.assertRaises(HTTPException) as raised:
            auth.get_current_user(f"Bearer {self.token(aud='another-api')}")

        self.assertEqual(raised.exception.status_code, 401)

    def test_rejects_token_without_required_scope(self):
        with self.assertRaises(HTTPException) as raised:
            auth.get_current_user(f"Bearer {self.token(scp='profile')}")

        self.assertEqual(raised.exception.status_code, 403)

    def test_rejects_token_from_another_tenant(self):
        with self.assertRaises(HTTPException) as raised:
            auth.get_current_user(f"Bearer {self.token(tid='99999999-2222-3333-4444-555555555555')}")

        self.assertEqual(raised.exception.status_code, 401)


class LocalAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "APP_ENV": "development",
            "AUTH_MODE": "local",
            "LOCAL_AUTH_USERNAME": "local.operator",
            "LOCAL_AUTH_PASSWORD": "safe-local-password",
            "LOCAL_AUTH_SIGNING_KEY": "a-local-development-signing-key-with-at-least-32-bytes",
            "LOCAL_AUTH_DISPLAY_NAME": "Local Operator",
        })
        self.environment.start()

    def tearDown(self):
        self.environment.stop()

    def test_local_credentials_issue_a_verified_token(self):
        response = auth.issue_local_access_token("Local.Operator", "safe-local-password")
        user = auth.get_current_user(f"Bearer {response['accessToken']}")

        self.assertEqual(user["preferred_username"], "local.operator")
        self.assertEqual(user["name"], "Local Operator")
        self.assertEqual(user["tid"], auth.LOCAL_TENANT_ID)
        self.assertEqual(user["groups"], [])
        self.assertEqual(response["user"]["id"], user["oid"])

    def test_rejects_invalid_local_credentials(self):
        with self.assertRaises(HTTPException) as raised:
            auth.issue_local_access_token("local.operator", "incorrect")

        self.assertEqual(raised.exception.status_code, 401)

    def test_rejects_tampered_local_access_token(self):
        response = auth.issue_local_access_token("local.operator", "safe-local-password")
        token = response["accessToken"]
        tampered_token = f"{token[:-1]}{'A' if token[-1] != 'A' else 'B'}"

        with self.assertRaises(HTTPException) as raised:
            auth.get_current_user(f"Bearer {tampered_token}")

        self.assertEqual(raised.exception.status_code, 401)

    def test_local_auth_is_rejected_outside_development(self):
        with patch.dict(os.environ, {"APP_ENV": "production"}):
            with self.assertRaises(RuntimeError):
                auth.get_auth_mode()

    def test_local_auth_requires_a_long_signing_key(self):
        with patch.dict(os.environ, {"LOCAL_AUTH_SIGNING_KEY": "too-short"}):
            with self.assertRaises(RuntimeError):
                auth.get_local_auth_settings()


if __name__ == "__main__":
    unittest.main()
