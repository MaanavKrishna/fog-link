"""Address handling: validation, AES-GCM encryption at rest, a keyed hash for caps, and token hashing.

The address is only ever held in memory while a message is sent. What is stored is the ciphertext (to send) and an
HMAC (to count). Error messages never repeat the input.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_ADDRESS = 254
# Conservative on purpose: plain ASCII local parts and dotted DNS names only. No quoted strings, comments or IP hosts.
_LOCAL = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
ADDRESS_RE = re.compile(rf"(?P<local>{_LOCAL})@(?P<domain>(?:{_LABEL}\.)+[A-Za-z]{{2,63}})")
_NONCE = 12


def normalise_address(raw: str) -> str:
    """Trimmed, with the domain in lower case. Raises ValueError (with a fixed message) when it does not qualify."""
    text = raw.strip()
    match = ADDRESS_RE.fullmatch(text)
    if len(text) > MAX_ADDRESS or match is None or len(match["local"]) > 64:
        raise ValueError("not a usable email address")
    return f"{match['local']}@{match['domain'].lower()}"


GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def canonical_mailbox(address: str) -> str:
    """The mailbox an address delivers to, as far as caps are concerned: lower case, no "+tag", and for Gmail no
    dots and one domain. Mail still goes to the address as typed; this only stops variants from dodging a cap."""
    local, _, domain = address.strip().lower().rpartition("@")
    local = local.split("+", 1)[0]
    if domain in GMAIL_DOMAINS:
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def address_mac(key: bytes, address: str) -> str:
    """HMAC-SHA256 of the canonical mailbox, for counting per address."""
    return hmac.new(key, canonical_mailbox(address).encode(), hashlib.sha256).hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_matches(token: str, stored_hashes: list[str]) -> bool:
    """Whether the token's hash equals any stored hash. Every hash is compared in constant time, and an empty
    list still costs one comparison, so timing says little about which part failed."""
    candidate = hash_token(token)
    found = False
    for stored in stored_hashes or ["0" * 64]:
        found |= hmac.compare_digest(candidate, stored) and bool(stored_hashes)
    return found


class AddressCipher:
    """AES-256-GCM with a random 96-bit nonce per message. The context (the watch id) is authenticated data, so a
    ciphertext copied onto another watch does not decrypt."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("the address key must be 32 bytes")
        self._aead = AESGCM(key)

    def encrypt(self, address: str, context: str) -> str:
        nonce = secrets.token_bytes(_NONCE)
        sealed = self._aead.encrypt(nonce, address.encode(), context.encode())
        return base64.b64encode(nonce + sealed).decode("ascii")

    def decrypt(self, blob: str, context: str) -> str:
        try:
            raw = base64.b64decode(blob, validate=True)
            return self._aead.decrypt(raw[:_NONCE], raw[_NONCE:], context.encode()).decode()
        except (InvalidTag, ValueError, UnicodeDecodeError):
            raise ValueError("the stored address could not be decrypted") from None
