# DRAFT issue (not sent): risc0-sys's vendored poolSTL doesn't compile with MSVC

> Status: draft for review; not filed.
> Target: [`risc0/risc0`](https://github.com/risc0/risc0/issues/new) (the `repository` that
> `risc0-sys` 1.5.1 declares), `risc0/sys/cxx/vendor/poolstl.hpp`.

**Title:** risc0-sys 1.5.1: vendored `poolstl.hpp` fails with MSVC when `Windows.h` is included
(C2589 on `std::min`/`std::max`)

**What happens.** Building bittensor-core 0.1.24 from its PyPI sdist on GitHub's
`windows-latest` runner (MSVC 14.52, rustc 1.100.1) fails in `risc0-circuit-recursion-sys`,
`risc0-circuit-keccak-sys` and `risc0-circuit-rv32im-sys`, each of which compiles risc0-sys's
C++ kernels:

```
error C2589: '(': illegal token on right side of '::'
```

**Cause.** `cxx/vendor/poolstl.hpp` calls `std::min(...)` and `std::max(...)` without
parentheses (lines 551, 1333 and 1896). When `<Windows.h>` comes first without `NOMINMAX`, its
`min`/`max` macros expand inside those calls.

**Reproduced.** [Upstream watch run 51781859543](https://github.com/Paulo-byt/localnet-lite/actions/runs/51781859543)
(its `core-wheel` job). With `CXXFLAGS=/DNOMINMAX` the error goes away. Setting `CXXFLAGS`
replaces the `-std` flag the kernels' build scripts pass, though, so the kernels then need
`/std:c++20` as well, because keccak and rv32im use designated initializers
([run 51889941802](https://github.com/Paulo-byt/localnet-lite/actions/runs/51889941802)).

**Suggested fix.** Write the calls as `(std::min)(a, b)` and `(std::max)(a, b)`, which the
macros can't capture, or define `NOMINMAX` in risc0-sys's `cc` build for MSVC targets.
