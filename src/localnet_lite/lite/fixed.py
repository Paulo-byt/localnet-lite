"""Fixed-point arithmetic as the subtensor runtime does it (the `fixed` crate), on Python ints.

A value is held as its raw bits: I32F32 has 32 fractional bits, I64F64 and U64F64 have 64,
and U96F32 has 32. Every operation here is on non-negative values, the only ones the epoch
and coinbase produce, so truncation toward zero and floor are the same thing:

- add/sub: exact on the bits (`saturating_sub` floors at 0);
- mul: (a * b) >> F, truncated;
- div: (a << F) // b, truncated; `safe_div` returns 0 when b == 0;
- to_int: bits >> F (the `saturating_to_num::<uN>()` of a non-negative value).

These match `fixed` for non-negative operands. Source: subtensor 24e1fc7b,
pallets/subtensor/src/epoch/math.rs (DECISIONS.md D12).
"""

from __future__ import annotations

F32 = 32  # I32F32, U96F32
F64 = 64  # I64F64, U64F64
ONE32 = 1 << F32
ONE64 = 1 << F64
U16_MAX = 65535
U64_MAX = (1 << 64) - 1


def from_int(n: int, frac: int = F32) -> int:
    return int(n) << frac


def mul(a: int, b: int, frac: int = F32) -> int:
    return (a * b) >> frac


def div(a: int, b: int, frac: int = F32) -> int:
    """`safe_div`: 0 when dividing by 0."""
    return 0 if b == 0 else (a << frac) // b


def sub(a: int, b: int) -> int:
    """`saturating_sub` on non-negative values."""
    return a - b if a > b else 0


def to_int(x: int, frac: int = F32) -> int:
    return x >> frac if x > 0 else 0


def to_float(x: int, frac: int = F32) -> float:
    return x / (1 << frac)


def u16_proportion(x: int) -> int:
    """`u16_proportion_to_fixed`: x / 65535 as I32F32."""
    return div(from_int(x), from_int(U16_MAX))


def proportion_to_u16(x: int) -> int:
    """`fixed_proportion_to_u16`: (x * 65535) as u16, truncated and saturated."""
    return min(U16_MAX, to_int(mul(x, from_int(U16_MAX))))


def f64_to_f32(x: int) -> int:
    """I64F64 -> I32F32 (`saturating_from_num`): drops the low 32 fractional bits."""
    return x >> (F64 - F32)


def normalize(xs: list[int]) -> list[int]:
    """`inplace_normalize`: x / sum(x); unchanged when the sum is 0."""
    total = sum(xs)
    return list(xs) if total == 0 else [div(x, total) for x in xs]


def normalize64(xs: list[int]) -> list[int]:
    total = sum(xs)
    return list(xs) if total == 0 else [div(x, total, F64) for x in xs]
