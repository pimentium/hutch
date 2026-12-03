"""DIGEST-MD5 helpers matching the Nabaztag:tag firmware's (quirky) behaviour."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

RESPONSE_PATTERN = re.compile(
    r'username="([^"]*)",nonce="([^"]*)",cnonce="([^"]*)",nc=([^,]*),qop=auth,'
    r'digest-uri="([^"]*)",response=([^,]*),charset=utf-8'
)


@dataclass(frozen=True)
class DigestResponse:
    username: str
    nonce: str
    cnonce: str
    nc: str
    digestUri: str
    response: str


def _Md5(data: bytes) -> bytes:
    return hashlib.md5(data).digest()


def _Md5Hex(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def GenerateNonce() -> str:
    return str(secrets.randbits(32))


def BuildChallenge(nonce: str) -> str:
    """Base64 challenge body for the SASL <challenge> element."""
    text = f'nonce="{nonce}",qop="auth",charset=utf-8,algorithm=md5-sess'
    return base64.b64encode(text.encode()).decode()


HIDDEN_FIELD = re.compile(r'\b(nonce|cnonce|response)=("?)[^",]*')


def _DecodeBase64(body: str) -> bytes:
    """Base64 decoding that also accepts a body whose '=' padding is missing."""
    text = "".join(body.split())
    return base64.b64decode(text + "=" * (-len(text) % 4))


def DescribeResponse(b64Body: str) -> str:
    """The bunny's SASL response for a log: the decoded text with the nonces and the digest hidden.

    Meant for the case where the response does not parse. The username (a MAC) and the other fields are not secret.
    """
    try:
        raw = _DecodeBase64(b64Body)
    except ValueError:
        return f"not base64 ({len(b64Body)} characters)"
    if not raw:
        return f"empty or not base64 ({len(b64Body)} characters)"
    text = raw.replace(b"\x00", b"~").decode("utf-8", errors="replace")
    return HIDDEN_FIELD.sub(lambda match: f"{match.group(1)}=<hidden>", text)[:300]


def ParseResponse(b64Body: str) -> DigestResponse | None:
    """Decode the bunny's SASL response. Returns None if it doesn't parse."""
    try:
        raw = _DecodeBase64(b64Body).replace(b"\x00", b"").decode()
    except ValueError:
        return None
    match = RESPONSE_PATTERN.search(raw)
    if not match:
        return None
    return DigestResponse(*match.groups())


def ComputeDigest(username: str, password: str, nonce: str, cnonce: str,
                  nc: str, digestUri: str, mode: str) -> str:
    """RFC 2831 style digest. mode is 'AUTHENTICATE' (client) or '' (server rspauth).

    The firmware appends a NUL byte to its cnonce when computing the digest.
    """
    ha1 = _Md5Hex(_Md5(f"{username}::{password}".encode()) + f":{nonce}:{cnonce}\x00".encode())
    ha2 = _Md5Hex(f"{mode}:{digestUri}".encode())
    return _Md5Hex(f"{ha1}:{nonce}:{nc}:{cnonce}\x00:auth:{ha2}".encode())


def VerifyResponse(parsed: DigestResponse, password: str, expectedNonce: str) -> bool:
    if not hmac.compare_digest(parsed.nonce, expectedNonce):
        return False
    expected = ComputeDigest(parsed.username, password, parsed.nonce, parsed.cnonce,
                             parsed.nc, parsed.digestUri, "AUTHENTICATE")
    return hmac.compare_digest(parsed.response, expected)


def BuildRspAuth(parsed: DigestResponse, password: str) -> str:
    """Base64 'rspauth=...' server proof."""
    digest = ComputeDigest(parsed.username, password, parsed.nonce, parsed.cnonce,
                           parsed.nc, parsed.digestUri, "")
    return base64.b64encode(f"rspauth={digest}".encode()).decode()


def DerivePassword(username: str, password: str) -> str:
    """The firmware registers 'password'; the server-side secret is username XOR password (hex)."""
    userBytes = bytes.fromhex(username)
    passBytes = bytes.fromhex(password)
    return bytes(a ^ b for a, b in zip(userBytes, passBytes)).hex()
