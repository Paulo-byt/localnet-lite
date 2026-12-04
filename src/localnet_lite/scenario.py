"""Scenario files: a plain-YAML list of chain actions, validated with pydantic.

    name: basic
    roles: {owner: charlie, miner: bob}      # role -> dev account (//Charlie, //Bob)
    steps:
      - {action: register_subnet, as: owner}
      - {action: register, as: miner}
      - {action: set_weights, as: owner, weights: {miner: 1.0}}
      - {action: set_weights, as: miner, weights: {owner: 1.0},
         expect: {error: NeuronNoValidatorPermit}}

Every step expects success unless it says `expect: {error: <ChainErrorName>}`. The first
step must be `register_subnet`: it creates the scenario's own subnet, which every later step
uses. Steps are chain-level only (the reference subnet's off-chain HTTP query between
validator and miner isn't a chain call, so a scenario doesn't model it).

Loading needs pydantic and PyYAML only; running a scenario needs the `sdk` extra
(`localnet_lite.runner`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .dev_keys import DEV_NAMES

DevName = Literal[DEV_NAMES]  # type: ignore[valid-type]
Role = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")]

# What each action submits (shown in reports): the pallet call behind the SDK intent.
CALLS = {
    "register_subnet": "SubtensorModule.register_network",
    "add_subnet": "SubtensorModule.register_network",
    "register": "SubtensorModule.burned_register",
    "start_call": "SubtensorModule.start_call",
    "set_hyperparameter": "AdminUtils.sudo_set_commit_reveal_weights_enabled",
    "serve_axon": "SubtensorModule.serve_axon",
    "set_weights": "SubtensorModule.set_mechanism_weights",
    "wait_blocks": "(wait)",
    "wait_epochs": "(wait)",
    "add_stake": "SubtensorModule.add_stake_limit",
    "remove_stake": "SubtensorModule.remove_stake",
}


class Expect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: str | None = Field(
        default=None,
        pattern=r"^[A-Z][A-Za-z0-9]+$",
        description="The chain error name this step must fail with; omit to expect success.",
    )

    @property
    def success(self) -> bool:
        return self.error is None


class _Step(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    expect: Expect = Field(default_factory=Expect)
    note: str | None = None


class _ByRole(_Step):
    as_: Role = Field(alias="as")


class RegisterSubnet(_ByRole):
    action: Literal["register_subnet"]


class AddSubnet(_ByRole):
    """Another subnet, owned by this role, next to the scenario's own: so several subnets
    emit at once and share each block's TAO (Phase 8B). `start_call` by the same role
    starts it. Neurons still register on the scenario's own subnet."""

    action: Literal["add_subnet"]


class Register(_ByRole):
    action: Literal["register"]


class StartCall(_ByRole):
    action: Literal["start_call"]


class SetHyperparameter(_ByRole):
    action: Literal["set_hyperparameter"]
    # The owner hyperparameter scenarios set: commit-reveal off (basic) or on (D18).
    name: Literal["commit_reveal_weights_enabled"]
    value: bool


class ServeAxon(_ByRole):
    action: Literal["serve_axon"]
    port: Annotated[int, Field(ge=1, le=65535)]
    ip: str | None = Field(default=None, description="default: a publishable local address")


class SetWeights(_ByRole):
    action: Literal["set_weights"]
    weights: Annotated[dict[Role, Annotated[float, Field(ge=0)]], Field(min_length=1)]
    wait_rate_limit: bool = Field(
        default=True,
        description="First wait out WeightsSetRateLimit (it runs from registration).",
    )


class WaitBlocks(_Step):
    action: Literal["wait_blocks"]
    blocks: Annotated[int, Field(ge=1, le=10_000)]


class AddStake(_ByRole):
    """Stake TAO from this role's coldkey onto a hotkey (default: its own), through the
    subnet's pool. Slippage-protected by default (5%), as the SDK's AddStake is."""

    action: Literal["add_stake"]
    amount_tao: Annotated[float, Field(gt=0)]
    hotkey: Role | None = Field(default=None, description="whose hotkey; default: own")
    slippage_protection: bool = True


class RemoveStake(_ByRole):
    action: Literal["remove_stake"]
    amount_alpha: Annotated[float, Field(gt=0)] | Literal["all"]
    hotkey: Role | None = None
    slippage_protection: bool = False


class WaitEpochs(_Step):
    """Wait until `epochs` more epochs have run (from the subnet's last epoch), so both
    chains are observed after the same number of epochs whatever their block timing."""

    action: Literal["wait_epochs"]
    epochs: Annotated[int, Field(ge=1, le=20)]


Step = Annotated[
    RegisterSubnet
    | AddSubnet
    | Register
    | StartCall
    | SetHyperparameter
    | ServeAxon
    | SetWeights
    | WaitBlocks
    | WaitEpochs
    | AddStake
    | RemoveStake,
    Field(discriminator="action"),
]


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=64)]
    description: str = ""
    roles: Annotated[dict[Role, DevName], Field(min_length=1)]
    # Why this scenario's Real parity can't pass yet (shown in CI; LIMITATIONS.md). CI runs
    # it and publishes the report, but doesn't fail on it. `lnl parity` still exits 1.
    parity_known_gap: str | None = None
    steps: Annotated[list[Step], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self) -> Scenario:
        accounts = list(self.roles.values())
        dupes = sorted({a for a in accounts if accounts.count(a) > 1})
        if dupes:
            raise ValueError(f"each role needs its own dev account; shared: {', '.join(dupes)}")
        if not isinstance(self.steps[0], RegisterSubnet):
            raise ValueError("the first step must be `register_subnet` (the scenario's subnet)")
        for i, step in enumerate(self.steps, 1):
            if i > 1 and isinstance(step, RegisterSubnet):
                raise ValueError(f"step {i}: only one `register_subnet` per scenario")
            if isinstance(step, AddSubnet) and step.as_ == self.owner:
                raise ValueError(f"step {i}: `add_subnet` needs a role other than the owner")
            used = [getattr(step, "as_", None), getattr(step, "hotkey", None)]
            if isinstance(step, SetWeights):
                used += list(step.weights)
            for role in filter(None, used):
                if role not in self.roles:
                    raise ValueError(
                        f"step {i} ({step.action}): unknown role {role!r}; "
                        f"declared roles: {', '.join(self.roles)}"
                    )
        return self

    @property
    def owner(self) -> str:
        return self.steps[0].as_  # type: ignore[union-attr]

    @property
    def subnet_owners(self) -> list[str]:
        """Roles that add another subnet (`add_subnet`), in order."""
        return [s.as_ for s in self.steps if isinstance(s, AddSubnet)]


def epoch_target(last_epoch: int, tempo: int, ref_block: int, epochs: int) -> int:
    """The block of the `epochs`-th epoch strictly after `ref_block`, when epochs run every
    `tempo` blocks from `last_epoch`. An epoch runs at the start of its block, so weights
    landing in an epoch block count from the next one."""
    first = last_epoch + ((ref_block - last_epoch) // tempo + 1) * tempo
    return first + (epochs - 1) * tempo


class ScenarioError(ValueError):
    """A scenario file that can't be read or doesn't validate (message is user-facing)."""


def load(path: str | Path) -> Scenario:
    import yaml

    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except OSError as e:
        raise ScenarioError(f"{p}: {e.strerror or e}") from None
    except yaml.YAMLError as e:
        raise ScenarioError(f"{p}: not valid YAML: {e}") from None
    if not isinstance(data, dict):
        raise ScenarioError(f"{p}: expected a mapping with name, roles and steps")
    try:
        return Scenario.model_validate(data)
    except ValidationError as e:
        lines = [f"{p}: invalid scenario"]
        for err in e.errors():
            where = ".".join(str(x) for x in err["loc"]) or "(top level)"
            lines.append(f"  {where}: {err['msg']}")
        raise ScenarioError("\n".join(lines)) from None
