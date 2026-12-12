"""Each computer's key (A8.4, R20.2): an Ed25519 key pair, its fingerprint, signing and checking,
the private key as a PKCS#8 PEM file's bytes, and the certificate TLS needs, which MusiKata writes
itself, as Python's `ssl` can use a certificate but can't make one.

Bytes in, bytes out: the file the private key is kept in (the shared settings folder, readable by
its user only) is an edge's to read and write, never this module's.

    key = new_key()
    pem = private_pem(key)                 # the file's bytes; key_from_pem(pem) == key
    fingerprint(key.public)                # 64 hex digits: SHA-256 of the 32-byte public key
    der = certificate(key)                 # X.509 v3, the same bytes for one key, always
    peer_public_key(der) == key.public     # anything but this layout: CertificateError
    sig = sign(key, PROOF, message)        # over `MusiKata proof v1\0` + message (or FOUNDING,
                                           # INTRODUCTION, REMOVAL, NAME: the cluster's, A8.9)
    verify(key.public, PROOF, message, sig)

Every signature but the certificate's names its purpose (A8.4): it is made over a fixed context,
`MusiKata <kind> v1` and a NUL, before the message, and checked against that context alone, so no
signature passes for another kind's, nor for a certificate's (DER, starting 0x30).

The certificate is a fixed DER layout (RFC 5280, with Ed25519 as RFC 8410 gives it): version 3,
a serial from the key's fingerprint, issuer and subject `CN=MusiKata`, valid from 1970-01-01 to
9999-12-31 23:59:59 (RFC 5280's "no well-defined expiration"), the public key, no extensions,
self-signed. Ed25519's signatures are deterministic, so one key always gives the same 230 bytes. A
peer's certificate is read only as far as its public key, and only when it is exactly this layout
around an Ed25519 key, signed by that key: whatever else it is, it is refused.

What comes from outside (a key file, a peer's certificate, a signature, a kept fingerprint) is taken
as bytes, a bytearray or a memoryview; anything else is refused as the rest is: KeyFileError,
CertificateError, or False. What only MusiKata hands in (a seed, a public key to fingerprint, a Key)
must be 32 bytes, else ValueError."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import string
from dataclasses import dataclass, field
from typing import TypeGuard

import nacl.exceptions
import nacl.signing

KEY_BYTES = 32  # an Ed25519 public key, and the seed its private key is made from
SIGNATURE_BYTES = 64

# DER: the algorithm identifier of Ed25519 (RFC 8410: OID 1.3.101.112, no parameters)
_ED25519 = bytes.fromhex("300506032b6570")
# DER: a Name of one CN, MusiKata, as a UTF8String
_NAME = bytes.fromhex("3013 3111 300f 0603550403 0c08") + b"MusiKata"
# DER: from 1970-01-01 (UTCTime, as RFC 5280 writes years before 2050) to 9999-12-31 23:59:59
# (GeneralizedTime): RFC 5280 4.1.2.5's "no well-defined expiration date"
_VALIDITY = (
    bytes.fromhex("3020 170d") + b"700101000000Z" + bytes.fromhex("180f") + b"99991231235959Z"
)
_SERIAL_BYTES = 16
# DER: the parts of the certificate around the serial, the public key and the signature
_TBS_HEAD = bytes.fromhex("308196 a003020102 0210")
_TBS_MIDDLE = _ED25519 + _NAME + _VALIDITY + _NAME + bytes.fromhex("302a") + _ED25519
_TBS_KEY = bytes.fromhex("032100")  # a BIT STRING of 33 bytes, none unused: the key
_CERT_HEAD = bytes.fromhex("3081e3")
_SIGNATURE = _ED25519 + bytes.fromhex("034100")  # a BIT STRING of 65 bytes: the signature
# where the public key and the signature are in the certificate, and its length
_KEY_AT = len(_CERT_HEAD) + len(_TBS_HEAD) + _SERIAL_BYTES + len(_TBS_MIDDLE) + len(_TBS_KEY)
_TBS_END = _KEY_AT + KEY_BYTES
CERTIFICATE_BYTES = _TBS_END + len(_SIGNATURE) + SIGNATURE_BYTES

# DER: PKCS#8's PrivateKeyInfo (RFC 5208, v1) around an Ed25519 seed, as RFC 8410 10.3 and OpenSSL
# write it: version 0, the algorithm, and the seed as an OCTET STRING inside an OCTET STRING
_PKCS8_HEAD = bytes.fromhex("302e020100") + _ED25519 + bytes.fromhex("04220420")
_PEM_BEGIN = b"-----BEGIN PRIVATE KEY-----"
_PEM_END = b"-----END PRIVATE KEY-----"
_CERT_BEGIN = b"-----BEGIN CERTIFICATE-----"
_CERT_END = b"-----END CERTIFICATE-----"
_HEX = frozenset(string.hexdigits)
_KIND = re.compile(r"[a-z]+")

PROOF = "proof"  # the caller's proof of its key (A8.6)
# the cluster's records (A8.9), each signed over its fixed binary layout
FOUNDING = "founding"
INTRODUCTION = "introduction"
REMOVAL = "removal"
NAME = "name"


class KeyFileError(ValueError):
    """A private key's file that isn't an Ed25519 key in PKCS#8 PEM, as private_pem writes it."""


class CertificateError(ValueError):
    """A certificate that isn't MusiKata's layout around an Ed25519 key, signed by that key."""


@dataclass(frozen=True)
class Key:
    """An Ed25519 key pair: the 32-byte seed its private key is made from, and its public key.
    ValueError unless both are 32 bytes and the public key is the seed's."""

    seed: bytes = field(repr=False)
    public: bytes

    def __post_init__(self) -> None:
        if not all(isinstance(b, bytes) and len(b) == KEY_BYTES for b in (self.seed, self.public)):
            raise ValueError(f"an Ed25519 key is a {KEY_BYTES}-byte seed and public key")
        if bytes(nacl.signing.SigningKey(self.seed).verify_key) != self.public:
            raise ValueError("the public key isn't the seed's")


def new_key() -> Key:
    """A new key pair, from the system's random numbers."""
    return _key(nacl.signing.SigningKey.generate())


def key_from_seed(seed: bytes) -> Key:
    """The key pair a 32-byte seed makes; ValueError for anything else."""
    raw = _bytes(seed)
    if raw is None or len(raw) != KEY_BYTES:
        raise ValueError(f"an Ed25519 seed is {KEY_BYTES} bytes")
    return _key(nacl.signing.SigningKey(raw))


def _key(signing: nacl.signing.SigningKey) -> Key:
    return Key(bytes(signing), bytes(signing.verify_key))


def _bytes(value: object) -> bytes | None:
    """`value` as bytes, when it is bytes, a bytearray or a memoryview; None otherwise."""
    if isinstance(value, bytes | bytearray):
        return bytes(value)
    return value.tobytes() if isinstance(value, memoryview) else None


def fingerprint(public: bytes) -> str:
    """A public key's fingerprint: the SHA-256 of its 32 bytes, in lower-case hexadecimal.
    ValueError for anything but 32 bytes."""
    raw = _bytes(public)
    if raw is None or len(raw) != KEY_BYTES:
        raise ValueError(f"an Ed25519 public key is {KEY_BYTES} bytes")
    return hashlib.sha256(raw).hexdigest()


def same_fingerprint(a: object, b: object) -> bool:
    """Whether two fingerprints are one, in either case: each must be text of 64 hexadecimal
    digits (ASCII's); False for anything else."""
    if not (_is_fingerprint(a) and _is_fingerprint(b)):
        return False
    return hmac.compare_digest(a.lower(), b.lower())


def _is_fingerprint(f: object) -> TypeGuard[str]:
    return isinstance(f, str) and len(f) == 64 and set(f) <= _HEX


def context(kind: str) -> bytes:
    """The fixed context a signature of `kind` is made over: `MusiKata <kind> v1` and a NUL
    (A8.4). ValueError unless `kind` is a word of lower-case ASCII letters."""
    if not isinstance(kind, str) or not _KIND.fullmatch(kind):
        raise ValueError(f"a signature's kind is a word of lower-case letters: {kind!r}")
    return b"MusiKata " + kind.encode() + b" v1\0"


def sign(key: Key, kind: str, message: bytes) -> bytes:
    """The 64-byte Ed25519 signature by `key` of `message` as a `kind` (`PROOF`): over its
    context, then the message."""
    return _sign(key, context(kind) + bytes(message))


def verify(public: bytes, kind: str, message: bytes, signature: bytes) -> bool:
    """Whether `signature` is `public`'s over `message` as a `kind`, its context before it, as
    libsodium checks it (S canonical, the key and R not of small order); False for anything that
    isn't, never an exception. ValueError for a kind that isn't one (MusiKata's own mistake)."""
    head, text = context(kind), _bytes(message)
    return text is not None and _verify(public, head + text, signature)


def _sign(key: Key, message: bytes) -> bytes:
    return bytes(nacl.signing.SigningKey(key.seed).sign(bytes(message)).signature)


def _verify(public: object, message: bytes, signature: object) -> bool:
    key, sig = _bytes(public), _bytes(signature)
    if key is None or sig is None or len(key) != KEY_BYTES or len(sig) != SIGNATURE_BYTES:
        return False
    try:
        nacl.signing.VerifyKey(key).verify(message, sig)
    except nacl.exceptions.BadSignatureError:
        return False
    return True


# ---------- the private key's file


def private_pem(key: Key) -> bytes:
    """The private key as a PKCS#8 PEM file's bytes, as OpenSSL writes an Ed25519 key."""
    return _pem(_PKCS8_HEAD + key.seed, _PEM_BEGIN, _PEM_END)


def key_from_pem(data: bytes) -> Key:
    """The key pair of a private key's file as private_pem writes it, with its line ends as any
    system's (LF or CRLF), a BOM before it or spaces around it. Raises KeyFileError on anything
    else: empty, cut short, not PEM, or another kind of key (RSA, P-256, X25519)."""
    raw = _bytes(data)
    if raw is None:
        raise KeyFileError("not bytes")
    der = _unpem(raw)
    if len(der) != len(_PKCS8_HEAD) + KEY_BYTES or not der.startswith(_PKCS8_HEAD):
        raise KeyFileError("not an Ed25519 private key in PKCS#8")
    return key_from_seed(der[len(_PKCS8_HEAD) :])


def _pem(der: bytes, begin: bytes, end: bytes) -> bytes:
    body = base64.b64encode(der)
    lines = [body[i : i + 64] for i in range(0, len(body), 64)]
    return b"\n".join([begin, *lines, end]) + b"\n"


def _unpem(data: bytes) -> bytes:
    """The DER inside one private key's PEM block, which must be all `data` holds."""
    text = data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").strip(b" \t\n")
    if not text:
        raise KeyFileError("empty")
    lines = text.split(b"\n")
    if lines[0] != _PEM_BEGIN or lines[-1] != _PEM_END or len(lines) < 3:
        raise KeyFileError("not PEM")
    try:
        return base64.b64decode(b"".join(line.strip(b" \t") for line in lines[1:-1]), validate=True)
    except binascii.Error:
        raise KeyFileError("not PEM: its base64 can't be read") from None


# ---------- the certificate


def _serial(public: bytes) -> bytes:
    """The certificate's serial: the first 16 bytes of the key's fingerprint, its first byte made
    0x40 to 0x7F, so the number is positive and of one length, as DER wants it."""
    digest = hashlib.sha256(public).digest()[:_SERIAL_BYTES]
    return bytes([digest[0] & 0x3F | 0x40]) + digest[1:]


def _tbs(public: bytes) -> bytes:
    """The certificate's to-be-signed part for a public key."""
    return _TBS_HEAD + _serial(public) + _TBS_MIDDLE + _TBS_KEY + public


def certificate(key: Key) -> bytes:
    """The key's certificate, DER: X.509 v3 as the module's doc says, self-signed, the same bytes
    every time for one key."""
    tbs = _tbs(key.public)
    return _CERT_HEAD + tbs + _SIGNATURE + _sign(key, tbs)


def certificate_pem(key: Key) -> bytes:
    """The key's certificate as PEM, for Python's `ssl` (load_cert_chain)."""
    return _pem(certificate(key), _CERT_BEGIN, _CERT_END)


def peer_public_key(der: object) -> bytes:
    """The 32-byte Ed25519 public key in a peer's certificate (DER, as getpeercert(True) gives it,
    None when the peer sent none). Raises CertificateError unless the certificate is exactly
    certificate()'s layout around that key, signed by it."""
    raw = _bytes(der)
    if raw is None:
        raise CertificateError(f"no certificate: {type(der).__name__}")
    if len(raw) != CERTIFICATE_BYTES:
        raise CertificateError(f"{len(raw)} bytes, not MusiKata's {CERTIFICATE_BYTES}")
    public = raw[_KEY_AT:_TBS_END]
    tbs = _tbs(public)
    if raw[: _TBS_END + len(_SIGNATURE)] != _CERT_HEAD + tbs + _SIGNATURE:
        raise CertificateError("not MusiKata's certificate around an Ed25519 key")
    if not _verify(public, tbs, raw[-SIGNATURE_BYTES:]):
        raise CertificateError("not signed by its own key")
    return public
