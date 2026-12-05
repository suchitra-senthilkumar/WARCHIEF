"""Pydantic models for every shared format (see docs/CONTRACTS.md).
Agents use these with `model.with_structured_output(<Model>)`."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ------------------------------------------------------------------ plan
class Deployment(BaseModel):
    troop: str
    count: int = Field(gt=0)
    x: float = Field(ge=0, lt=44)
    y: float = Field(ge=0, lt=44)
    at: float = Field(default=0, ge=0, description="seconds after battle start")
    spread: float = Field(default=1.0, ge=0, le=4)


class SpellCast(BaseModel):
    spell: str
    x: float = Field(ge=0, lt=44)
    y: float = Field(ge=0, lt=44)
    at: float = Field(ge=0)


class Plan(BaseModel):
    name: str
    rationale: str = ""
    deployments: list[Deployment] = Field(min_length=1)
    spells: list[SpellCast] = []

    def to_sim(self) -> dict:
        """Plain dict in the simulator's plan format."""
        return self.model_dump(exclude={"rationale"})


# ------------------------------------------------------------- agent outputs
class Threat(BaseModel):
    id: str
    why: str


class TrapZone(BaseModel):
    x: int
    y: int
    likelihood: float = Field(ge=0, le=1)


class ScoutBriefing(BaseModel):
    key_threats: list[Threat]
    air_threats: list[str] = []
    ground_threats: list[str] = []
    cc_coverage_note: str = ""
    trap_zones: list[TrapZone] = []
    uncertain: list[str] = []


class TacticianOutput(BaseModel):
    plans: list[Plan] = Field(min_length=1, max_length=3)
    response_to_critic: str = ""


class CriticVerdict(BaseModel):
    verdict: Literal["accept", "reject"]
    reason: str
    message_to_tactician: str = ""
    tweak_plan: Plan | None = None


class UpgradePriority(BaseModel):
    upgrade: str
    weight: int = Field(ge=1, le=10)
    reason: str
    hero_war_conflict: bool = False


class EconomyOutput(BaseModel):
    priorities: list[UpgradePriority] = Field(min_length=1)


class ChiefVerdict(BaseModel):
    verdict: Literal["approve", "veto"]
    failed_rules: list[str] = []
    player_plan: str = ""
    callout_script: list[str] = []
    clan_castle_request: str = ""
    memory_note: str = ""


# ------------------------------------------------------------------ events
Agent = Literal["scout", "tactician", "critic", "chief", "economy", "system"]
Kind = Literal["thinking", "proposal", "simulation", "verdict", "final", "error"]


class Event(BaseModel):
    t: float
    agent: Agent
    to: str = "all"
    round: int = 0
    kind: Kind
    text: str
    data: dict = {}
