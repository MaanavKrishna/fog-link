"""Standard Web Push: message encryption (RFC 8291, aes128gcm per RFC 8188) and VAPID (RFC 8292), with the
`cryptography` package only. The payload is a short JSON alert with no personal data."""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

RECORD_SIZE = 4096
TTL_SECONDS = 6 * 3600
# Push services that browsers use. A subscription endpoint elsewhere is refused, so a watch cannot make this server
# send requests to an arbitrary host.
ALLOWED_PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    ".notify.windows.com",
    ".push.apple.com",
)


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def allowed_endpoint(endpoint: str) -> bool:
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.hostname or len(endpoint) > 1000 or parts.port not in (None, 443):
        return False
    host = parts.hostname.lower()
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in ALLOWED_PUSH_HOSTS)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(
    payload: bytes,
    p256dh: str,
    auth: str,
    *,
    salt: bytes | None = None,
    server_key: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """aes128gcm body for one subscription (RFC 8291 section 3.4). `salt` and `server_key` are for tests only."""
    ua_public_bytes = b64u_decode(p256dh)
    auth_secret = b64u_decode(auth)
    ua_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public_bytes)
    server = server_key or ec.generate_private_key(ec.SECP256R1())
    server_public = server.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    shared = server.exchange(ec.ECDH(), ua_public)
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public_bytes + server_public, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    if len(payload) > RECORD_SIZE - 17 - 86:
        raise ValueError("push payload too large")
    ciphertext = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(server_public)]) + server_public
    return header + ciphertext


def decrypt(body: bytes, ua_private: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """Receiver side of RFC 8291, used by the tests to check `encrypt`."""
    salt, idlen = body[:16], body[20]
    server_public_bytes = body[21 : 21 + idlen]
    ciphertext = body[21 + idlen :]
    server_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server_public_bytes)
    ua_public = ua_private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    shared = ua_private.exchange(ec.ECDH(), server_public)
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + ua_public + server_public_bytes, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    plain = AESGCM(cek).decrypt(nonce, ciphertext, None)
    return plain.rstrip(b"\x00")[:-1]


@dataclass
class Vapid:
    private_key: ec.EllipticCurvePrivateKey
    subject: str  # mailto: or https: contact for the push service

    @classmethod
    def from_raw(cls, raw_b64u: str, subject: str) -> Vapid:
        value = int.from_bytes(b64u_decode(raw_b64u), "big")
        return cls(ec.derive_private_key(value, ec.SECP256R1()), subject)

    @property
    def public_key(self) -> str:
        """Application server key for PushManager.subscribe (base64url uncompressed point)."""
        return b64u(
            self.private_key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        )

    def header(self, endpoint: str, now: float | None = None) -> str:
        parts = urlsplit(endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int((now or time.time()) + 12 * 3600),
            "sub": self.subject,
        }
        signing = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}).encode()) + "." + b64u(json.dumps(claims).encode())
        der = self.private_key.sign(signing.encode(), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        token = signing + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={token}, k={self.public_key}"


def send(client: httpx.Client, vapid: Vapid, endpoint: str, p256dh: str, auth: str, message: dict[str, str]) -> int:
    """POST one encrypted push. Returns the HTTP status (201 sent, 404/410 subscription gone)."""
    if not allowed_endpoint(endpoint):
        raise ValueError("push endpoint not allowed")
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), p256dh, auth)
    response = client.post(
        endpoint,
        content=body,
        headers={
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(TTL_SECONDS),
            "Urgency": "high",
            "Authorization": vapid.header(endpoint),
        },
    )
    return response.status_code
