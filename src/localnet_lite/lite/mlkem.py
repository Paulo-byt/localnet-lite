"""A format-valid ML-KEM-768 *public* key for Lite's MEV Shield, with no library and no secret.

Why this is enough: Lite never decrypts a shielded extrinsic. LiteSubstrate signs the inner
extrinsic itself and records the call before the SDK encrypts it (docs/LITE_CHAIN_SPEC.md
§5.3). The SDK only needs a public key it can encrypt to.

What "format-valid" means (FIPS 203 encapsulation-key check): ML-KEM-768 has k = 3
polynomials of 256 coefficients each, every coefficient < q = 3329, ByteEncode12-packed
(2 coefficients per 3 bytes), followed by the 32-byte seed rho. 3 * 384 + 32 = 1184 bytes.
No decapsulation key exists, so nobody, Lite included, can decrypt what is encrypted to it.
That's fine for local dev: security strength is irrelevant here (DECISIONS.md D8).

Why no library: the SDK's own native core (bittensor_core) exposes `encrypt_mlkem768` but
no key generation, and none of the SDK's dependencies provide ML-KEM. Building the public
key from `secrets` avoids adding a dependency; tests check that the SDK's own
`encrypt_mlkem768` accepts it.
"""

from __future__ import annotations

import secrets

Q = 3329
K = 3
N = 256
EK_BYTES = K * N * 12 // 8 + 32  # 1184


def encapsulation_key() -> bytes:
    """A random, format-valid ML-KEM-768 encapsulation (public) key."""
    out = bytearray()
    for _ in range(K * N // 2):
        a, b = secrets.randbelow(Q), secrets.randbelow(Q)
        out += bytes((a & 0xFF, (a >> 8) | ((b & 0x0F) << 4), b >> 4))
    out += secrets.token_bytes(32)
    return bytes(out)


def is_format_valid(ek: bytes) -> bool:
    """FIPS 203 modulus check: every 12-bit coefficient < q, and the right length."""
    if len(ek) != EK_BYTES:
        return False
    body = ek[: K * N * 12 // 8]
    for i in range(0, len(body), 3):
        b0, b1, b2 = body[i], body[i + 1], body[i + 2]
        if (b0 | ((b1 & 0x0F) << 8)) >= Q or ((b1 >> 4) | (b2 << 4)) >= Q:
            return False
    return True
