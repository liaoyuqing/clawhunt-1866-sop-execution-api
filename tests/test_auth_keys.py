"""Bearer token verification: key material, rotation and algorithm confusion.

The service never mints production tokens, it only verifies them. These tests pin
the three properties that decision implies:

* an SSO token signed with a private key verifies against the deployed public key;
* when a public key is configured, a symmetric HS256 token is *not* accepted -- even
  one signed with the public key bytes, the classic algorithm-confusion forgery;
* during a rotation the outgoing key still verifies until it is retired.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import Settings
from app.core.errors import Unauthorized
from app.core.security import decode_token, principal_from_token, sign_token


@pytest.fixture(scope="module")
def keypair() -> tuple[str, str]:
    """A throwaway RSA keypair generated per test run, never stored on disk."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return private_pem, public_pem


def _claims(**overrides) -> dict:
    payload = {
        "sub": "sso-actor",
        "org_id": str(uuid.uuid4()),
        "site_ids": [str(uuid.uuid4())],
        "role": "operator",
        "iat": int(time.time()),
    }
    payload.update(overrides)
    return payload


def test_token_signed_with_the_sso_private_key_verifies(keypair):
    private_pem, public_pem = keypair
    settings = Settings(auth_public_key=public_pem, auth_secret="")
    token = sign_token(_claims(), private_pem, algorithm="RS256")
    principal = principal_from_token(token, settings)
    assert principal.role == "operator"
    assert principal.subject == "sso-actor"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _hs256_token_forged_with(secret: bytes, claims: dict) -> str:
    """Build the algorithm-confusion token by hand: the attacker owns no key.

    This is what the forgery looks like in the wild -- no library stops you, you
    just base64 a header that says HS256 and HMAC the *public* key bytes.
    """
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    body = _b64(json.dumps(claims).encode("utf-8"))
    signing_input = f"{header}.{body}".encode("ascii")
    signature = _b64(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return f"{header}.{body}.{signature}"


def test_symmetric_token_is_rejected_once_a_public_key_is_configured(keypair):
    """Algorithm confusion: an HS256 token signed with the public key must not pass."""
    _private_pem, public_pem = keypair
    settings = Settings(auth_public_key=public_pem, auth_secret="still-configured")
    forged = _hs256_token_forged_with(public_pem.encode("utf-8"), _claims())
    with pytest.raises(Unauthorized) as excinfo:
        principal_from_token(forged, settings)
    assert excinfo.value.message == "malformed token"
    # and the symmetric secret is not consulted as a fallback either
    symmetric_only = sign_token(_claims(), "still-configured", algorithm="HS256")
    with pytest.raises(Unauthorized):
        principal_from_token(symmetric_only, settings)


def test_previous_public_key_still_verifies_during_rotation(keypair):
    private_pem, public_pem = keypair
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    old_private = other.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    settings = Settings(
        auth_public_key=public_pem,
        auth_public_key_previous=other.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("utf-8"),
    )
    fresh = sign_token(_claims(), private_pem, algorithm="RS256")
    stale = sign_token(_claims(sub="old-actor"), old_private, algorithm="RS256")
    assert principal_from_token(fresh, settings).subject == "sso-actor"
    assert principal_from_token(stale, settings).subject == "old-actor"


def test_token_signed_by_an_unknown_private_key_is_rejected(keypair):
    _private_pem, public_pem = keypair
    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    stranger_pem = stranger.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    settings = Settings(auth_public_key=public_pem)
    with pytest.raises(Unauthorized):
        principal_from_token(sign_token(_claims(), stranger_pem, algorithm="RS256"), settings)


def test_algorithm_none_token_is_rejected_even_with_a_public_key(keypair):
    _private_pem, public_pem = keypair
    settings = Settings(auth_public_key=public_pem)
    header = _b64(json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8"))
    body = _b64(json.dumps(_claims()).encode("utf-8"))
    unsigned = f"{header}.{body}."
    with pytest.raises(Unauthorized):
        decode_token(unsigned, settings.verification_material(), 3600)


def test_missing_key_material_fails_loudly():
    settings = Settings(auth_secret="", auth_public_key="")
    with pytest.raises(RuntimeError) as excinfo:
        settings.verification_material()
    assert "SOPDASH_AUTH_SECRET is not set" in str(excinfo.value)
