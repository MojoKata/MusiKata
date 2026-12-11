"""Each computer's key (src/musikata_core/sync/keys.py; A8.4, R20.2): the Ed25519 key pair, its
PKCS#8 PEM bytes read back, its fingerprint, signing and checking, and the X.509 certificate
MusiKata writes itself: the same bytes for one key, field by field what RFC 5280 and RFC 8410 say
(checked by a DER walk of the test's own, a construction of the test's own and Python's `ssl`), used
by Python's `ssl` on both ends of a real TLS 1.3 handshake on loopback; and a peer's certificate
read only as far as its key, everything else refused with CertificateError.

Why: the key is what every copy trusts a computer by (R20.2, A8.9). A certificate `ssl` won't load
stops sync on every computer; one that changes from start to start breaks nothing today but makes
the bytes no one can check; and a peer's certificate read loosely (another key type, extensions, a
byte flipped, bytes after it) is the door a stranger's certificate would come through. The private
key's file and a peer's certificate are data from outside (testing.md, "Shapes": `sync.keys`): a
file cut short, another kind of key, another program's certificate, any bytes at all."""

import base64
import hashlib
import socket
import ssl
import threading

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from waits import WAIT_S

from musikata_core.sync import keys
from musikata_core.sync.keys import CertificateError, KeyFileError

# RFC 8032 7.1, test 1: a seed, its public key and its signature of the empty message
RFC_SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
RFC_PUBLIC = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
RFC_SIGNATURE = bytes.fromhex(
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b4"
    "6bd25bf5f0595bbe24655141438e7a100b"
)
RFC_FINGERPRINT = "21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9"
# the RFC key's certificate, by its SHA-256: any change to how the certificate is made fails here
RFC_CERTIFICATE_SHA256 = "677aad9af175502ccd41ef3c801738c2d144a87de564888e4037042858039dc2"

seeds = st.binary(min_size=32, max_size=32)


def pem(label: str, body: str) -> bytes:
    """A PEM block from its base64: the bodies below, made by OpenSSL 3.5 (`openssl genpkey`, and
    `openssl req -x509 -new -subj /CN=MusiKata`), with the labels joined here."""
    return f"-----BEGIN {label}-----\n{body}\n-----END {label}-----\n".encode()


# OpenSSL's Ed25519 key, which private_pem must write byte for byte
OPENSSL_ED25519 = "MC4CAQAwBQYDK2VwBCIEIJQq1vdFeMl4ggPnkO4riwTTQwKX86+mZqewxDVWIQ3C"
# other kinds of key, as OpenSSL writes them in PKCS#8: X25519 (32 bytes too), Ed448, P-256, RSA
OTHER_KEYS = {
    "x25519": "MC4CAQAwBQYDK2VuBCIEIHj0t2eXTRYTqXLfitmLF1yqo4jig/MIgOvGDeVEucJ1",
    "ed448": "MEcCAQAwBQYDK2VxBDsEObuNuwrmCI/ORRvk4eU2SU0tjTFTn4WZqCToIoSmaKkk\n"
    "1I8eyXZ4e6s5r5QGJEV25zxDOms3RcgKnw==",
    "p256": "MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQghzSe4dSETBFjLG9o\n"
    "QLU9HPow9XcqZUSJIpNCp+rVWbuhRANCAARsvxHXaF+cg93tN/ljJk5reKhYuAr/\n"
    "VDZJG6Vq4be86ML86AGwIQu3qzicnAgWuh7z9ftIKzPPVc1uvRMnPvSa",
    "rsa": "MIICeAIBADANBgkqhkiG9w0BAQEFAASCAmIwggJeAgEAAoGBAOnhxmGk8G1yX1Gg\n"
    "xANe2hCv8EUkbkGlJZ4yMg6w434SPbGBz4WYiDdWzIheekmt5rdnBMoVD1R0TD+f\n"
    "a4v1knwgSIlihXu0lwvV78GV0w7a+dDe5dJcun/db8NCuDfUkw56iGwrW7FvEWUz\n"
    "NPSf1LSkZSpBQ9STFnR8kXWieeTDAgMBAAECgYEA1NVvyXXmkUKueUL6fTK48Mya\n"
    "suEHMNfPltmI8hOIwjZpS/qcVa/L7cggUszfLeOB/E5Ubm2hyLIYnSE/JltwU6U5\n"
    "xzIC2f+doDsX4qGjDc/qp9QauyWWBXAKVK5JY+G6JYd8OI4kWPwriBfUHmZXDYHd\n"
    "fVzw3N8rG1i+ZqfqTPkCQQD6bJGAos38+C2k19W+x9qK8Z3znTeuOG0Ax+t2ya6c\n"
    "z2TSSGrV1WeL0MYyBb6/4QCmOGyZMNeFiXNSfC/+aZOfAkEA7xbqUJAalfTHT0g0\n"
    "UzoZEGKd+HjXmXCYNCRVxSHVugqWJA4gUwbZJtgW1RLnnuW0t/mwclpHbceuQ5yU\n"
    "Cro8XQJBAOt7yjsXXPJDgdBf8awMDNLZL7mUnnZiswWn+SBjuKHWWC1xUZ0wpsUQ\n"
    "Fj+VrXCLqWuk5WIMTq5QuTPYed0X9GsCQB2XGXLVEuVCQTSXvBoc06NKgUCSPCS6\n"
    "Yav6Xz8hm+EFlGVr9iYwb8m17sV6LH5m8YHffi347GQy1Wd6xnu5ZuUCQQDg9n7Z\n"
    "3Oz1DB2X+O1kj9o+wcVTE7qRqwj4tWILOxPR/EYIs6AiN2zjz0O0q4ScSaBUxgVs\n"
    "xmHKr5KRNlUUCHAA",
}
# other programs' certificates, as `openssl req -x509` makes them: an Ed25519 one with OpenSSL's
# extensions (key identifiers, CA:TRUE) and a year's validity, a P-256 one and an RSA one
OTHER_CERTIFICATES = {
    "ed25519 with extensions": "MIIBOjCB7aADAgECAhRlw6paOKje910GuCRb0+gPJ/3A3DAFBgMrZXAwEzERMA8G\n"
    "A1UEAwwITXVzaUthdGEwHhcNMjYxMjExMTQzOTMyWhcNMjYxMjEyMTQzOTMyWjAT\n"
    "MREwDwYDVQQDDAhNdXNpS2F0YTAqMAUGAytlcAMhAJGUHsj7Jj0Txtze0p3AmiqO\n"
    "016N5nPliEWeAHVnWm5ho1MwUTAdBgNVHQ4EFgQUPyjGS/dsl+hyPQE5MJ/nvWMG\n"
    "uR0wHwYDVR0jBBgwFoAUPyjGS/dsl+hyPQE5MJ/nvWMGuR0wDwYDVR0TAQH/BAUw\n"
    "AwEB/zAFBgMrZXADQQBlwagw6DECfDr2vrL9ALredYqmCxbOcU5YGfZsrs8qM8JP\n"
    "qFmUWgsIOxDoV6trtFwJnKpQM1woVa5AOEwt3SQE",
    "p256": "MIIBfDCCASGgAwIBAgIUNKWfZTYciaT9KNBHQmHTsbcdGakwCgYIKoZIzj0EAwIw\n"
    "EzERMA8GA1UEAwwITXVzaUthdGEwHhcNMjYxMjExMTQzOTMyWhcNMjYxMjEyMTQz\n"
    "OTMyWjATMREwDwYDVQQDDAhNdXNpS2F0YTBZMBMGByqGSM49AgEGCCqGSM49AwEH\n"
    "A0IABGy/EddoX5yD3e03+WMmTmt4qFi4Cv9UNkkbpWrht7zowvzoAbAhC7erOJyc\n"
    "CBa6HvP1+0grM89VzW69Eyc+9JqjUzBRMB0GA1UdDgQWBBSzsx2+OcHLRcqtL+s3\n"
    "i4n67Sbb6DAfBgNVHSMEGDAWgBSzsx2+OcHLRcqtL+s3i4n67Sbb6DAPBgNVHRMB\n"
    "Af8EBTADAQH/MAoGCCqGSM49BAMCA0kAMEYCIQCfp+/V2nfuVEm851EAImVqm2mx\n"
    "mBB25cLNvbXbS/uGWAIhAJayEfNS7T0Ka6oeYnEWyMTY2/MQSqGKqOF4zwG0++o7",
    "rsa": "MIICAjCCAWugAwIBAgIUQX7ecsnG93r0QgXH0onyX2slV2owDQYJKoZIhvcNAQEL\n"
    "BQAwEzERMA8GA1UEAwwITXVzaUthdGEwHhcNMjYxMjExMTQzOTMyWhcNMjYxMjEy\n"
    "MTQzOTMyWjATMREwDwYDVQQDDAhNdXNpS2F0YTCBnzANBgkqhkiG9w0BAQEFAAOB\n"
    "jQAwgYkCgYEA6eHGYaTwbXJfUaDEA17aEK/wRSRuQaUlnjIyDrDjfhI9sYHPhZiI\n"
    "N1bMiF56Sa3mt2cEyhUPVHRMP59ri/WSfCBIiWKFe7SXC9XvwZXTDtr50N7l0ly6\n"
    "f91vw0K4N9STDnqIbCtbsW8RZTM09J/UtKRlKkFD1JMWdHyRdaJ55MMCAwEAAaNT\n"
    "MFEwHQYDVR0OBBYEFHiIzW7M4FyX8IWDHOmw78VRvNCwMB8GA1UdIwQYMBaAFHiI\n"
    "zW7M4FyX8IWDHOmw78VRvNCwMA8GA1UdEwEB/wQFMAMBAf8wDQYJKoZIhvcNAQEL\n"
    "BQADgYEAwczqMYCXUcw002NWyEgHd3x+Sl9+6nJMQJY9T7AtIpws19FcCpvab5SR\n"
    "ySSLj72rgr7vfd174eavMY1/XWeUBGWxRFML1mtbW5by9t74P3L4DRSAj3rOYODo\n"
    "7vDCJAYuQ6JPRrlgQ9cSQ0aJf9UgAZ79tE6VLGnIPmvCTaPmRwM=",
}


# ---------- DER, the test's own: a walk to read with, and a builder to make other layouts


def tlv(tag: int, content: bytes) -> bytes:
    """One DER element: its tag, its length (short or long form, minimal) and its content."""
    n = len(content)
    if n < 0x80:
        return bytes([tag, n]) + content
    size = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(size)]) + size + content


def walk(der: bytes) -> list[tuple[int, bytes]]:
    """The DER elements one after another in `der`, each (tag, content), the lengths minimal and
    nothing left over; AssertionError otherwise."""
    out = []
    while der:
        tag, first = der[0], der[1]
        if first < 0x80:
            n, at = first, 2
        else:
            k = first & 0x7F
            assert 1 <= k <= 2 and der[2] != 0, "a long length, minimal"
            n, at = int.from_bytes(der[2 : 2 + k], "big"), 2 + k
            assert n >= 0x80, "the long form only where the short one can't hold it"
        assert len(der) >= at + n, "cut short"
        out.append((tag, der[at : at + n]))
        der = der[at + n :]
    return out


def one(der: bytes, tag: int) -> bytes:
    [(t, content)] = walk(der)
    assert t == tag, (hex(t), hex(tag))
    return content


ED25519_OID = bytes.fromhex("2b6570")  # 1.3.101.112
X25519_OID = bytes.fromhex("2b656e")  # 1.3.101.110
CN_OID = bytes.fromhex("550403")  # 2.5.4.3
UTF8, PRINTABLE = 0x0C, 0x13


def serial_of(public: bytes) -> bytes:
    """The serial A8.4 gives a key: the first 16 bytes of its fingerprint, the first one made
    0x40 to 0x7F (positive, one length), worked out here apart from the module."""
    d = hashlib.sha256(public).digest()[:16]
    return bytes([0x40 | d[0] % 0x40]) + d[1:]


def name(cn: bytes = b"MusiKata", kind: int = UTF8) -> bytes:
    return tlv(0x30, tlv(0x31, tlv(0x30, tlv(0x06, CN_OID) + tlv(kind, cn))))


A8_4_VALIDITY = (b"700101000000Z", b"99991231235959Z")


def build(
    key,
    *,
    version=True,
    serial=None,
    alg=ED25519_OID,
    issuer=None,
    subject=None,
    validity=A8_4_VALIDITY,
    key_oid=ED25519_OID,
    extensions=b"",
    sign_alg=ED25519_OID,
    public=None,
):
    """A certificate as RFC 5280 lays one out, every part given or A8.4's, signed by `key`."""
    public = key.public if public is None else public
    tbs = tlv(
        0x30,
        (tlv(0xA0, tlv(0x02, b"\x02")) if version else b"")
        + tlv(0x02, serial_of(public) if serial is None else serial)
        + tlv(0x30, tlv(0x06, alg))
        + (name() if issuer is None else issuer)
        + tlv(0x30, tlv(0x17, validity[0]) + tlv(0x18, validity[1]))
        + (name() if subject is None else subject)
        + tlv(0x30, tlv(0x30, tlv(0x06, key_oid)) + tlv(0x03, b"\x00" + public))
        + extensions,
    )
    sig = keys.sign(key, tbs)
    return tlv(0x30, tbs + tlv(0x30, tlv(0x06, sign_alg)) + tlv(0x03, b"\x00" + sig))


# ---------- the key


def test_a_key_is_its_seed_and_public_key_each_32_bytes_and_hides_its_seed():
    a, b = keys.new_key(), keys.new_key()
    assert len(a.seed) == len(a.public) == 32 and a != b
    assert keys.key_from_seed(a.seed) == a
    assert repr(a.seed) not in repr(a) and repr(a.public) in repr(a)
    assert keys.key_from_seed(RFC_SEED).public == RFC_PUBLIC


@pytest.mark.parametrize("n", [0, 31, 33, 64])
def test_a_seed_of_another_length_is_refused(n):
    with pytest.raises(ValueError, match="32 bytes"):
        keys.key_from_seed(bytes(n))


def test_the_key_file_is_openssls_pkcs8_byte_for_byte():
    """Shapes: a key made and read back, the same bytes OpenSSL writes for it."""
    theirs = pem("PRIVATE KEY", OPENSSL_ED25519)
    key = keys.key_from_pem(theirs)
    assert keys.private_pem(key) == theirs
    assert keys.private_pem(key).startswith(b"-----BEGIN PRIVATE KEY-----\n")


@given(seeds)
@example(bytes(32))
@example(b"\xff" * 32)
def test_any_key_comes_back_from_its_file(seed):
    key = keys.key_from_seed(seed)
    assert keys.key_from_pem(keys.private_pem(key)) == key


def test_a_key_file_with_another_systems_line_ends_a_bom_or_spaces_around_it_is_read():
    """Shapes: CRLF (a file copied from Windows), a BOM, blank lines and spaces around it."""
    key = keys.key_from_seed(RFC_SEED)
    mine = keys.private_pem(key)
    for shape in (
        mine.replace(b"\n", b"\r\n"),
        b"\xef\xbb\xbf" + mine,
        b"\n\n  " + mine + b"  \n\n",
        mine.rstrip(b"\n"),
        mine.replace(b"\n-----END", b"  \n-----END"),
    ):
        assert keys.key_from_pem(shape) == key, shape


def test_a_key_file_empty_cut_short_or_not_pem_is_refused():
    """Shapes: empty, spaces only, cut short at every byte, not PEM, garbage in its base64, another
    PEM label, a certificate where the key should be, two keys in one file."""
    mine = keys.private_pem(keys.key_from_seed(RFC_SEED))
    shapes = [b"", b" \n\t", mine[:-1].replace(b"-----END", b"-----EN"), b"not a key\n"]
    shapes += [mine[:n] for n in range(len(mine) - len(b"-----\n"))]
    shapes += [
        mine.replace(b"MC4C", b"MC4*"),
        mine.replace(b"MC4C", b"MC4"),
        mine.replace(b"PRIVATE KEY", b"EC PRIVATE KEY"),
        mine.replace(b"BEGIN", b"BEGIN ", 1),
        keys.certificate_pem(keys.key_from_seed(RFC_SEED)),
        mine + mine,
        b"\x00" + mine,
        mine.replace(b"\n", b"\r"),
        "-----BEGIN PRIVATE KEY-----\nMC4CAQ€\n-----END PRIVATE KEY-----\n".encode(),
    ]
    for shape in shapes:
        with pytest.raises(KeyFileError):
            keys.key_from_pem(shape)


@pytest.mark.parametrize("kind", sorted(OTHER_KEYS))
def test_another_kind_of_key_is_refused(kind):
    """Shapes: another kind of key, RSA, P-256, Ed448, and X25519's 32 bytes under its own OID."""
    with pytest.raises(KeyFileError, match="not an Ed25519 private key"):
        keys.key_from_pem(pem("PRIVATE KEY", OTHER_KEYS[kind]))


@given(st.binary(max_size=300))
@example(pem("PRIVATE KEY", base64.b64encode(bytes(48)).decode()))
@example(pem("PRIVATE KEY", "===="))
def test_any_bytes_as_a_key_file_are_refused_with_its_own_error(data):
    with pytest.raises(KeyFileError):
        keys.key_from_pem(data)


# ---------- the fingerprint, signing and checking


def test_the_fingerprint_is_the_sha256_of_the_public_key_in_lower_case_hex():
    assert keys.fingerprint(RFC_PUBLIC) == RFC_FINGERPRINT
    assert keys.fingerprint(RFC_PUBLIC) == hashlib.sha256(RFC_PUBLIC).hexdigest()


def test_a_fingerprint_in_upper_case_is_the_same_and_what_isnt_one_never_is():
    """Shapes: a fingerprint in upper case (kept by another program or by hand)."""
    upper = RFC_FINGERPRINT.upper()
    assert keys.same_fingerprint(upper, RFC_FINGERPRINT)
    assert keys.same_fingerprint(RFC_FINGERPRINT, RFC_FINGERPRINT)
    other = keys.fingerprint(keys.key_from_seed(bytes(32)).public)
    for a, b in (
        (other, RFC_FINGERPRINT),
        (RFC_FINGERPRINT[:-1], RFC_FINGERPRINT[:-1]),  # cut short, though the two agree
        (RFC_FINGERPRINT + "0", RFC_FINGERPRINT + "0"),
        ("", ""),
        ("g" * 64, "g" * 64),  # not hexadecimal
        (" " + RFC_FINGERPRINT[1:], " " + RFC_FINGERPRINT[1:]),
        ("０" * 64, "０" * 64),  # full-width digits, which str.isdigit takes
    ):
        assert not keys.same_fingerprint(a, b), (a, b)


def test_signing_is_rfc_8032s():
    key = keys.key_from_seed(RFC_SEED)
    assert keys.sign(key, b"") == RFC_SIGNATURE
    assert keys.verify(RFC_PUBLIC, b"", RFC_SIGNATURE)


def test_checking_takes_its_own_and_refuses_any_bit_flipped_in_message_signature_or_key():
    """Shapes: a signature over other bytes, by another key, cut short; every bit of each."""
    key = keys.key_from_seed(RFC_SEED)
    message = b"MusiKata \x00\xff sync"
    sig = keys.sign(key, message)
    assert keys.verify(key.public, message, sig)

    def flips(b: bytes):
        for i in range(len(b) * 8):
            yield b[: i // 8] + bytes([b[i // 8] ^ (1 << i % 8)]) + b[i // 8 + 1 :]

    assert not any(keys.verify(key.public, m, sig) for m in flips(message))
    assert not any(keys.verify(key.public, message, s) for s in flips(sig))
    assert not any(keys.verify(p, message, sig) for p in flips(key.public))
    assert not keys.verify(keys.new_key().public, message, sig)
    assert not keys.verify(key.public, message + b"\x00", sig)
    for n in (0, 1, 31, 33, 63, 65):
        assert not keys.verify(key.public, message, (sig * 2)[:n])
        assert not keys.verify((key.public * 2)[:n], message, sig)


@given(st.binary(max_size=40), st.binary(max_size=20), st.binary(max_size=70))
@example(bytes(32), b"", bytes(64))  # the identity point and a zero signature
@example(b"\x01" + bytes(31), b"", b"\x01" + bytes(63))
@example(b"\xff" * 32, b"x", b"\xff" * 64)
def test_checking_any_bytes_is_false_and_never_raises(public, message, signature):
    assert keys.verify(public, message, signature) is False


@given(seeds, st.binary(max_size=200))
def test_any_key_checks_its_own_signature_of_anything(seed, message):
    key = keys.key_from_seed(seed)
    assert keys.verify(key.public, message, keys.sign(key, message))


# ---------- the certificate


def test_one_key_gives_the_same_certificate_byte_for_byte():
    """Shapes: the certificate made from a key twice, byte for byte the same."""
    key = keys.key_from_seed(RFC_SEED)
    der = keys.certificate(key)
    assert der == keys.certificate(keys.key_from_seed(RFC_SEED)) == keys.certificate(key)
    assert len(der) == keys.CERTIFICATE_BYTES == 230
    assert hashlib.sha256(der).hexdigest() == RFC_CERTIFICATE_SHA256
    assert keys.certificate(keys.new_key()) != der


def test_the_certificate_is_the_layout_rfc_5280_gives_built_here_apart():
    key = keys.key_from_seed(RFC_SEED)
    assert keys.certificate(key) == build(key)


def test_the_certificate_holds_each_field_a8_4_names():
    """A walk of the DER, field by field: X.509 v3, the serial from the fingerprint, Ed25519, CN=
    MusiKata as issuer and subject, 1970 to 9999-12-31, the key, no extensions, self-signed."""
    key = keys.key_from_seed(RFC_SEED)
    der = keys.certificate(key)
    tbs_der, alg, sig = walk(one(der, 0x30))
    assert tbs_der[0] == 0x30 and alg == (0x30, tlv(0x06, ED25519_OID))
    parts = walk(tbs_der[1])
    assert [t for t, _ in parts] == [0xA0, 0x02, 0x30, 0x30, 0x30, 0x30, 0x30]  # no [3]: extensions
    version, serial, sig_alg, issuer, validity, subject, spki = (c for _, c in parts)
    assert one(version, 0x02) == b"\x02"  # v3
    assert serial == serial_of(key.public) and len(serial) == 16 and 0x40 <= serial[0] < 0x80
    assert serial[1:] == bytes.fromhex(RFC_FINGERPRINT)[1:16]
    assert one(sig_alg, 0x06) == ED25519_OID
    for n in (issuer, subject):
        rdn = one(one(n, 0x31), 0x30)
        assert walk(rdn) == [(0x06, CN_OID), (UTF8, b"MusiKata")]
    assert walk(validity) == [(0x17, b"700101000000Z"), (0x18, b"99991231235959Z")]
    spki_alg, bits = walk(spki)
    assert spki_alg == (0x30, tlv(0x06, ED25519_OID)) and bits == (0x03, b"\x00" + key.public)
    assert sig[0] == 0x03 and sig[1][0] == 0 and len(sig[1]) == 65
    assert keys.verify(key.public, tlv(0x30, tbs_der[1]), sig[1][1:])
    assert keys.certificate_pem(key) == pem(
        "CERTIFICATE",
        "\n".join(base64.b64encode(der).decode()[i : i + 64] for i in range(0, 308, 64)),
    )


@given(seeds)
def test_any_keys_certificate_gives_back_its_key_and_fingerprint(seed):
    key = keys.key_from_seed(seed)
    der = keys.certificate(key)
    assert keys.peer_public_key(der) == key.public
    assert keys.fingerprint(keys.peer_public_key(der)) == keys.fingerprint(key.public)
    assert der == build(key)


def _context(side, me, peer, tmp_path):
    """A TLS 1.3 context for `side` with `me`'s certificate and key, trusting `peer`'s certificate
    alone, under OpenSSL's strict X.509 checks."""
    ctx = ssl.SSLContext(side)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    folder = tmp_path / ("listener" if side == ssl.PROTOCOL_TLS_SERVER else "caller")
    folder.mkdir()
    (folder / "cert.pem").write_bytes(keys.certificate_pem(me))
    (folder / "key.pem").write_bytes(keys.private_pem(me))
    ctx.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.verify_flags |= ssl.VERIFY_X509_STRICT
    ctx.load_verify_locations(cadata=keys.certificate(peer))
    return ctx


def test_pythons_ssl_takes_the_certificate_in_a_tls_13_handshake_as_listener_and_as_caller(
    tmp_path,
):
    """Shapes: accepted by Python's `ssl` in a TLS 1.3 handshake as listener and as caller, on
    loopback: each end loads its key file and certificate, checks the other's against it, and reads
    the other's key from what it presented, by its fingerprint. Python's own parse of the
    certificate (getpeercert) gives A8.4's fields."""
    listener, caller = keys.new_key(), keys.new_key()
    server = _context(ssl.PROTOCOL_TLS_SERVER, listener, caller, tmp_path)
    client = _context(ssl.PROTOCOL_TLS_CLIENT, caller, listener, tmp_path)
    seen: dict[str, object] = {}

    with socket.create_server(("127.0.0.1", 0)) as sock:
        sock.settimeout(WAIT_S)

        def listen():
            try:
                conn, _ = sock.accept()
                conn.settimeout(WAIT_S)
                with server.wrap_socket(conn, server_side=True) as tls:
                    seen["listener saw"] = tls.getpeercert(binary_form=True)
                    tls.sendall(b"ok")
                    tls.recv(1)
            except Exception as e:  # handed to the test's thread, which fails on it
                seen["listener failed"] = e

        thread = threading.Thread(target=listen, daemon=True)
        thread.start()
        with (
            socket.create_connection(sock.getsockname(), timeout=WAIT_S) as raw,
            client.wrap_socket(raw) as tls,
        ):
            assert tls.version() == "TLSv1.3"
            fields = tls.getpeercert()
            caller_saw = tls.getpeercert(binary_form=True)
            assert tls.recv(2) == b"ok"
            tls.sendall(b".")
        thread.join(WAIT_S)
    assert "listener failed" not in seen, seen
    assert keys.fingerprint(keys.peer_public_key(caller_saw)) == keys.fingerprint(listener.public)
    assert keys.peer_public_key(seen["listener saw"]) == caller.public
    assert fields == {
        "subject": ((("commonName", "MusiKata"),),),
        "issuer": ((("commonName", "MusiKata"),),),
        "version": 3,
        "serialNumber": serial_of(listener.public).hex().upper(),
        "notBefore": "Jan  1 00:00:00 1970 GMT",
        "notAfter": "Dec 31 23:59:59 9999 GMT",
    }


def test_every_byte_of_the_certificate_flipped_or_cut_short_is_refused():
    """Shapes: cut short at every byte, every byte flipped (one bit, and all eight), bytes after
    it."""
    der = keys.certificate(keys.key_from_seed(RFC_SEED))
    shapes = [der[:n] for n in range(len(der))]
    shapes += [
        der[:i] + bytes([der[i] ^ x]) + der[i + 1 :] for i in range(len(der)) for x in (1, 0xFF)
    ]
    shapes += [der + b"\x00", der + der, b"\x00" + der[:-1], der[1:] + b"\x30"]
    for shape in shapes:
        with pytest.raises(CertificateError):
            keys.peer_public_key(shape)


@pytest.mark.parametrize("program", sorted(OTHER_CERTIFICATES))
def test_another_programs_certificate_is_refused(program):
    """Shapes: a peer's certificate of another layout (OpenSSL's), with extensions, an ECDSA or an
    RSA key."""
    der = base64.b64decode(OTHER_CERTIFICATES[program])
    with pytest.raises(CertificateError):
        keys.peer_public_key(der)


# basicConstraints (2.5.29.19), CA:TRUE, as the one extension
CA_TRUE = tlv(0x30, tlv(0x06, bytes.fromhex("551d13")) + tlv(0x04, tlv(0x30, b"\x01\x01\xff")))
LAYOUTS = {
    "with an extension (CA:TRUE)": dict(extensions=tlv(0xA3, tlv(0x30, CA_TRUE))),
    "with no extensions but an empty [3]": dict(extensions=tlv(0xA3, tlv(0x30, b""))),
    "version 1": dict(version=False),
    "serial of another value": dict(serial=b"\x41" + bytes(15)),
    "serial a byte shorter": dict(serial=serial_of(RFC_PUBLIC)[:15]),
    "serial with a leading zero": dict(serial=b"\x00" + serial_of(RFC_PUBLIC)[:15]),
    "issuer another name": dict(issuer=name(b"Musikata")),
    "subject another name": dict(subject=name(b"Laptop  ")),
    "the name as a PrintableString": dict(
        issuer=name(kind=PRINTABLE), subject=name(kind=PRINTABLE)
    ),
    "valid from another time": dict(validity=(b"700101000001Z", b"99991231235959Z")),
    "valid until another time": dict(validity=(b"700101000000Z", b"99991231235958Z")),
    "X25519's OID around the key": dict(key_oid=X25519_OID),
    "signed as X25519": dict(alg=X25519_OID, sign_alg=X25519_OID),
    "the outer algorithm another": dict(sign_alg=X25519_OID),
}


@pytest.mark.parametrize("layout", sorted(LAYOUTS))
def test_a_certificate_of_another_layout_signed_by_its_own_key_is_refused(layout):
    """Shapes: a peer's certificate of another layout, with extensions, of another length: each
    signed by its own Ed25519 key, so only its layout is wrong."""
    key = keys.key_from_seed(RFC_SEED)
    der = build(key, **LAYOUTS[layout])
    assert walk(der) and der != keys.certificate(key)
    with pytest.raises(CertificateError):
        keys.peer_public_key(der)


def test_a_certificate_signed_by_another_key_is_refused():
    """The layout around one key, signed by another: what a stranger presenting a copy's key
    without its private key would have."""
    mine, theirs = keys.key_from_seed(RFC_SEED), keys.new_key()
    der = build(theirs, public=mine.public)
    assert len(der) == keys.CERTIFICATE_BYTES
    with pytest.raises(CertificateError, match="not signed by its own key"):
        keys.peer_public_key(der)


@given(st.binary(max_size=400))
@example(keys.certificate(keys.key_from_seed(RFC_SEED))[:-1] + b"\x00")
@example(bytes(keys.CERTIFICATE_BYTES))
def test_any_bytes_as_a_certificate_are_refused_never_raising_another_error(data):
    with pytest.raises(CertificateError):
        keys.peer_public_key(data)


@given(st.binary(min_size=keys.CERTIFICATE_BYTES, max_size=keys.CERTIFICATE_BYTES))
def test_any_bytes_of_a_certificates_length_are_refused(data):
    with pytest.raises(CertificateError):
        keys.peer_public_key(data)


@given(seeds, st.integers(0, 229), st.integers(1, 255))
def test_any_keys_certificate_with_any_byte_changed_is_refused(seed, at, xor):
    der = bytearray(keys.certificate(keys.key_from_seed(seed)))
    der[at] ^= xor
    with pytest.raises(CertificateError):
        keys.peer_public_key(bytes(der))
