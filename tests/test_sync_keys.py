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
import ssl

import nacl.exceptions
import nacl.signing
import pytest
from hypothesis import example, given
from hypothesis import strategies as st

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
# the caller's proof of A8.6, signed by the RFC key over the empty message: any change to the
# context it is made over fails here
RFC_PROOF_OF_NOTHING = bytes.fromhex(
    "6bd5cbbf891bc0b2509ed1ec1f5c1fb81967a8aac9065cfa8aa2db4bea6fcdfc544003dfa9e39e73118cedf9e5cd8b"
    "81e96148b2c182b55742d51f9c7b70bc08"
)


def raw_sign(key: keys.Key, message: bytes) -> bytes:
    """Ed25519 as RFC 8032 gives it, over the message alone: no context (the certificate's)."""
    return nacl.signing.SigningKey(key.seed).sign(message).signature


def raw_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    try:
        nacl.signing.VerifyKey(public).verify(message, signature)
    except nacl.exceptions.BadSignatureError:
        return False
    return True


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
    sig = raw_sign(key, tbs)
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
    with pytest.raises(ValueError, match="an Ed25519 seed is 32 bytes"):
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


# DER: PKCS#8's head before an Ed25519 seed, as RFC 8410 10.3 gives it, here apart from the module
PKCS8_HEAD = bytes.fromhex("302e020100300506032b657004220420")


@pytest.mark.parametrize("n", [0, 1, 31, 33, 64])
def test_a_well_formed_key_file_around_a_seed_of_another_length_is_refused(n):
    """Shapes: PEM and PKCS#8's head as they should be, the seed cut short or too long."""
    data = pem("PRIVATE KEY", base64.b64encode(PKCS8_HEAD + bytes(range(n))).decode())
    with pytest.raises(KeyFileError, match="not an Ed25519 private key"):
        keys.key_from_pem(data)


def test_a_stray_byte_inside_the_key_files_base64_is_refused_wherever_it_is():
    """Shapes: PEM with garbage: a byte base64 has no place for, put between any two of the body's,
    is never skipped over (as base64 left unvalidated would)."""
    mine = keys.private_pem(keys.key_from_seed(RFC_SEED))
    head, body, tail = mine.split(b"\n", 2)
    for stray in (b"*", b"-", b"_", b".", b"!", b"\x00", b"\xff", b"~", b"\\"):
        for at in range(1, len(body)):
            shape = b"\n".join([head, body[:at] + stray + body[at:], tail])
            with pytest.raises(KeyFileError, match="base64"):
                keys.key_from_pem(shape)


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


FULL_WIDTH = (
    "０１２３４５６７８９" * 6 + "ａｂｃｄ"
)  # 64 characters, digits and letters, not ASCII's
MALFORMED = [
    FULL_WIDTH,
    RFC_FINGERPRINT.upper().replace("A", "Ａ"),
    RFC_FINGERPRINT[:-1],
    RFC_FINGERPRINT + "0",
    "g" + RFC_FINGERPRINT[1:],
    " " + RFC_FINGERPRINT[1:],
    "",
    None,
    0x21FE,
    [RFC_FINGERPRINT],
    list(RFC_FINGERPRINT),
    RFC_FINGERPRINT.encode(),
    bytes.fromhex(RFC_FINGERPRINT),
]


@pytest.mark.parametrize("bad", MALFORMED, ids=range(len(MALFORMED)))
def test_a_fingerprint_beside_one_that_isnt_is_never_the_same_whichever_comes_first(bad):
    """Each argument is checked: a valid fingerprint and one that isn't, in either place, are
    never the same, never an exception."""
    assert keys.same_fingerprint(RFC_FINGERPRINT, bad) is False
    assert keys.same_fingerprint(bad, RFC_FINGERPRINT) is False
    assert keys.same_fingerprint(bad, bad) is False


def test_signing_is_rfc_8032s_over_the_kinds_context_then_the_message():
    """A8.4: `MusiKata proof v1` and a NUL, then the message, signed as RFC 8032 signs."""
    key = keys.key_from_seed(RFC_SEED)
    assert raw_sign(key, b"") == RFC_SIGNATURE  # the test's own signing is RFC 8032's
    assert keys.context(keys.PROOF) == b"MusiKata proof v1\x00"
    assert keys.sign(key, keys.PROOF, b"") == raw_sign(key, b"MusiKata proof v1\x00")
    assert keys.sign(key, keys.PROOF, b"") == RFC_PROOF_OF_NOTHING
    assert keys.sign(key, "removal", b"m") == raw_sign(key, b"MusiKata removal v1\x00m")
    assert keys.verify(RFC_PUBLIC, keys.PROOF, b"", RFC_PROOF_OF_NOTHING)


def test_a_signature_passes_only_as_its_own_kind_never_without_its_context():
    """A8.4: a proof can't pass for an introduction, nor a signature of the bare bytes (as a
    certificate's is) for a proof, nor a proof's for the bare bytes with its context in them."""
    key = keys.key_from_seed(RFC_SEED)
    message = b"\x30 the bytes signed"
    proof = keys.sign(key, keys.PROOF, message)
    assert keys.verify(key.public, keys.PROOF, message, proof)
    for kind in ("introduction", "removal", "proofs", "proo", "a"):
        assert not keys.verify(key.public, kind, message, proof)
        assert not keys.verify(key.public, keys.PROOF, b"", keys.sign(key, kind, b"")), kind
    bare = raw_sign(key, message)
    assert not keys.verify(key.public, keys.PROOF, message, bare)
    assert not raw_verify(key.public, message, proof)
    # the context's NUL ends the kind: `proof` over `x` is never `proofx`'s over nothing
    assert not keys.verify(key.public, "proofx", b"", keys.sign(key, keys.PROOF, b"x"))


@pytest.mark.parametrize(
    "kind", ["", "Proof", "proof v1", "proof\n", "pr00f", "é", None, b"proof", 1]
)
def test_a_kind_that_isnt_a_lower_case_word_is_a_valueerror(kind):
    key = keys.key_from_seed(RFC_SEED)
    with pytest.raises(ValueError, match="a signature's kind is a word of lower-case letters"):
        keys.sign(key, kind, b"")
    with pytest.raises(ValueError, match="a signature's kind is a word of lower-case letters"):
        keys.verify(key.public, kind, b"", bytes(64))


def test_checking_takes_its_own_and_refuses_any_bit_flipped_in_message_signature_or_key():
    """Shapes: a signature over other bytes, by another key, cut short; every bit of each."""
    key = keys.key_from_seed(RFC_SEED)
    message = b"MusiKata \x00\xff sync"
    sig = keys.sign(key, keys.PROOF, message)
    assert keys.verify(key.public, keys.PROOF, message, sig)

    def flips(b: bytes):
        for i in range(len(b) * 8):
            yield b[: i // 8] + bytes([b[i // 8] ^ (1 << i % 8)]) + b[i // 8 + 1 :]

    def check(public: bytes, m: bytes, s: bytes) -> bool:
        return keys.verify(public, keys.PROOF, m, s)

    assert not any(check(key.public, m, sig) for m in flips(message))
    assert not any(check(key.public, message, s) for s in flips(sig))
    assert not any(check(p, message, sig) for p in flips(key.public))
    assert not check(keys.new_key().public, message, sig)
    assert not check(key.public, message + b"\x00", sig)
    for n in (0, 1, 31, 33, 63, 65):
        assert not check(key.public, message, (sig * 2)[:n])
        assert not check((key.public * 2)[:n], message, sig)


@given(st.binary(max_size=40), st.binary(max_size=20), st.binary(max_size=70))
@example(bytes(32), b"", bytes(64))  # the identity point and a zero signature
@example(b"\x01" + bytes(31), b"", b"\x01" + bytes(63))
@example(b"\xff" * 32, b"x", b"\xff" * 64)
def test_checking_any_bytes_is_false_and_never_raises(public, message, signature):
    assert keys.verify(public, keys.PROOF, message, signature) is False


# the order of Ed25519's group: S and S + L are one scalar, and only S < L is canonical (RFC 8032)
L = 2**252 + 27742317777372353535851937790883648493
# points of small order, and encodings that aren't canonical (y of p or more, -0): as keys or R
SMALL_ORDER = [
    bytes.fromhex(h)
    for h in (
        "0100000000000000000000000000000000000000000000000000000000000000",
        "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
        "0000000000000000000000000000000000000000000000000000000000000080",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
        "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac03fa",
        "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
        "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc85",
        "0100000000000000000000000000000000000000000000000000000000000080",
        "eeffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
        "edffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
    )
]


def plus_l(sig: bytes, m: int) -> bytes:
    """The signature with S + m·L: the same scalar, written as no signer writes it."""
    return sig[:32] + (int.from_bytes(sig[32:], "little") + m * L).to_bytes(32, "little")


@pytest.mark.parametrize("m", [1, 2, 3])
def test_a_signature_whose_s_isnt_canonical_is_refused_and_so_is_its_certificate(m):
    """Malleability: S + L, S + 2L and S + 3L check out as S does in a loose verifier; here they
    don't, so a signature has one form, and a certificate one set of bytes."""
    key = keys.key_from_seed(RFC_SEED)
    sig = keys.sign(key, keys.PROOF, b"hello")
    assert keys.verify(key.public, keys.PROOF, b"hello", sig)
    assert not keys.verify(key.public, keys.PROOF, b"hello", plus_l(sig, m))
    der = keys.certificate(key)
    with pytest.raises(CertificateError, match="not signed by its own key"):
        keys.peer_public_key(der[:-64] + plus_l(der[-64:], m))


def test_a_key_or_r_of_small_order_or_not_canonical_never_checks_out():
    """A small-order key with a small-order R and S = 0 is the forgery that holds for every
    message in a verifier that lets it: refused for each pair, as a signature and around a
    certificate."""
    for public in SMALL_ORDER:
        for r in SMALL_ORDER:
            for message in (b"", b"x", b"hello"):
                forged = r + bytes(32)
                assert not keys.verify(public, keys.PROOF, message, forged), (public, r)
            der = build(keys.key_from_seed(RFC_SEED), public=public)
            with pytest.raises(CertificateError):
                keys.peer_public_key(der[:-64] + r + bytes(32))


@given(seeds, st.binary(max_size=200))
def test_any_key_checks_its_own_signature_of_anything(seed, message):
    key = keys.key_from_seed(seed)
    assert keys.verify(key.public, keys.PROOF, message, keys.sign(key, keys.PROOF, message))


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
    assert raw_verify(key.public, tlv(0x30, tbs_der[1]), sig[1][1:])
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


def listening(key, folder):
    """A listener's TLS 1.3 context as A8.6 has it: its certificate and key loaded from files, as
    Python's `ssl` loads them, and no certificate asked of the caller."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    folder.mkdir()
    (folder / "cert.pem").write_bytes(keys.certificate_pem(key))
    (folder / "key.pem").write_bytes(keys.private_pem(key))
    ctx.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    assert ctx.verify_mode == ssl.CERT_NONE
    return ctx


def calling():
    """A caller's TLS 1.3 context as A8.6 has it: no CA and no host name checked, the listener's key
    read from its certificate after the handshake, by its fingerprint."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def handshake(listener_ctx, caller_ctx):
    """A real TLS handshake between the two contexts, both ends in memory (ssl.MemoryBIO): no socket
    or thread. Either end's failure fails the test naming that end, its own error the cause. Then a
    byte each way, so an alert sent late shows too."""
    l_in, l_out, c_in, c_out = (ssl.MemoryBIO() for _ in range(4))
    ends = {
        "listener": listener_ctx.wrap_bio(l_in, l_out, server_side=True),
        "caller": caller_ctx.wrap_bio(c_in, c_out),
    }
    done: set[str] = set()

    def step(name, act):
        try:
            return act(ends[name])
        except ssl.SSLWantReadError:
            return None
        except ssl.SSLError as e:
            raise AssertionError(f"the {name} failed: {e}") from e
        finally:
            l_in.write(c_out.read())
            c_in.write(l_out.read())

    for _ in range(10):
        for name in ("caller", "listener"):
            if name not in done and step(name, lambda end: end.do_handshake() or True):
                done.add(name)
    assert done == {"caller", "listener"}, done
    step("listener", lambda end: end.write(b"!"))
    assert step("caller", lambda end: end.read(1)) == b"!"
    step("caller", lambda end: end.write(b"?"))
    assert step("listener", lambda end: end.read(1)) == b"?"
    return ends["listener"], ends["caller"]


def test_a_tls_13_handshake_gives_the_caller_the_listeners_key_from_its_certificate(tmp_path):
    """Shapes: accepted by Python's `ssl` in a TLS 1.3 handshake as listener and as caller: the
    listener loads its key file and certificate, the caller checks no CA, reads the listener's key
    from the certificate it presented (getpeercert(binary_form=True)) and compares its fingerprint
    (A8.6); the listener asks for no certificate, so it has none of the caller's."""
    key = keys.key_from_seed(RFC_SEED)
    listener, caller = handshake(listening(key, tmp_path / "l"), calling())
    assert caller.version() == listener.version() == "TLSv1.3"
    presented = caller.getpeercert(binary_form=True)
    assert presented == keys.certificate(key)
    assert keys.same_fingerprint(keys.fingerprint(keys.peer_public_key(presented)), RFC_FINGERPRINT)
    assert listener.getpeercert(binary_form=True) is None
    with pytest.raises(CertificateError, match="no certificate"):
        keys.peer_public_key(listener.getpeercert(binary_form=True))


def test_each_of_several_listeners_gives_one_caller_its_own_fingerprint(tmp_path):
    """Several computers, every certificate named CN=MusiKata: one caller's context, with nothing
    trusted, reads each listener's own key, and no other's."""
    many = [keys.key_from_seed(bytes([i]) * 32) for i in range(1, 6)]
    caller_ctx = calling()
    seen = []
    for n, key in enumerate(many):
        _, caller = handshake(listening(key, tmp_path / str(n)), caller_ctx)
        seen.append(keys.fingerprint(keys.peer_public_key(caller.getpeercert(binary_form=True))))
    assert seen == [keys.fingerprint(k.public) for k in many]
    assert len(set(seen)) == len(many)


def test_pythons_own_parse_of_the_certificate_gives_a8_4s_fields(tmp_path):
    """OpenSSL's reading of the certificate, field by field, under its strict X.509 checks: a caller
    that trusts this one certificate, which is only how getpeercert() shows the fields, never how
    MusiKata trusts a peer (A8.6, above)."""
    key = keys.key_from_seed(RFC_SEED)
    parsing = calling()
    parsing.verify_mode = ssl.CERT_REQUIRED
    parsing.verify_flags |= ssl.VERIFY_X509_STRICT
    parsing.load_verify_locations(cadata=keys.certificate(key))
    _, caller = handshake(listening(key, tmp_path / "l"), parsing)
    assert caller.getpeercert() == {
        "subject": ((("commonName", "MusiKata"),),),
        "issuer": ((("commonName", "MusiKata"),),),
        "version": 3,
        "serialNumber": serial_of(key.public).hex().upper(),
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


# ---------- what isn't bytes, and bytes in other forms


@pytest.mark.parametrize(
    "value",
    [None, "x" * 230, 230, {}, [0] * 230, object()],
    ids=["None", "str", "int", "dict", "list", "object"],
)
def test_what_isnt_bytes_is_no_certificate(value):
    """getpeercert(binary_form=True) gives None when the peer sent no certificate; that, and
    anything else not bytes, is CertificateError."""
    with pytest.raises(CertificateError, match="no certificate"):
        keys.peer_public_key(value)


@pytest.mark.parametrize(
    "value", [None, "text", 5, [1], object()], ids=["None", "str", "int", "list", "object"]
)
def test_what_isnt_bytes_is_no_key_file_and_checks_nothing(value):
    with pytest.raises(KeyFileError, match="not bytes"):
        keys.key_from_pem(value)
    key = keys.key_from_seed(RFC_SEED)
    sig = keys.sign(key, keys.PROOF, b"")
    assert keys.verify(value, keys.PROOF, b"", sig) is False
    assert keys.verify(key.public, keys.PROOF, value, sig) is False
    assert keys.verify(key.public, keys.PROOF, b"", value) is False


@pytest.mark.parametrize(
    "value",
    [b"", bytes(31), bytes(33), None, "a" * 32, 32],
    ids=["0 bytes", "31 bytes", "33 bytes", "None", "str", "int"],
)
def test_a_public_key_or_seed_that_isnt_32_bytes_is_a_valueerror(value):
    """What only MusiKata hands in is a mistake of its own when wrong: ValueError, said plainly."""
    with pytest.raises(ValueError, match="an Ed25519 public key is 32 bytes"):
        keys.fingerprint(value)
    with pytest.raises(ValueError, match="an Ed25519 seed is 32 bytes"):
        keys.key_from_seed(value)


def test_a_key_is_only_a_32_byte_seed_and_its_own_public_key():
    key = keys.key_from_seed(RFC_SEED)
    for seed, public in (
        (key.seed[:31], key.public),
        (key.seed, key.public + b"\x00"),
        (b"x", key.public),
        (bytearray(key.seed), key.public),
        ("a" * 32, key.public),
    ):
        with pytest.raises(ValueError, match="32-byte seed and public key"):
            keys.Key(seed, public)
    with pytest.raises(ValueError, match="isn't the seed's"):
        keys.Key(bytes(32), key.public)
    assert keys.Key(key.seed, key.public) == key


@pytest.mark.parametrize("form", [bytes, bytearray, memoryview], ids=lambda f: f.__name__)
def test_bytes_a_bytearray_and_a_memoryview_are_read_alike(form):
    key = keys.key_from_seed(RFC_SEED)
    der, sig = keys.certificate(key), keys.sign(key, keys.PROOF, b"m")
    assert keys.peer_public_key(form(der)) == key.public
    assert keys.verify(form(key.public), keys.PROOF, form(b"m"), form(sig))
    assert not keys.verify(form(key.public), keys.PROOF, form(b"n"), form(sig))
    assert keys.key_from_pem(form(keys.private_pem(key))) == key
    assert keys.key_from_seed(form(RFC_SEED)) == key
    assert keys.fingerprint(form(key.public)) == RFC_FINGERPRINT
    assert keys.sign(key, keys.PROOF, form(b"m")) == sig
    with pytest.raises(CertificateError):
        keys.peer_public_key(form(der[:-1]))
