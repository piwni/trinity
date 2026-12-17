"""Shoe-mileage report. Produced by analysis.shoes from the private ledger
plus runs in the activity store. Worst-wins across the pairs still in rotation.
"""

from __future__ import annotations

import datetime as dt
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from trinity import SCHEMA_VERSION


class ShoeFlag(str, Enum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"

    @property
    def severity(self) -> int:
        return {"green": 0, "amber": 1, "red": 2}[self.value]


def worst(flags: list[ShoeFlag]) -> ShoeFlag:
    if not flags:
        return ShoeFlag.GREEN
    return max(flags, key=lambda f: f.severity)


class ShoePairResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    role: str
    shoe_class: str
    active: bool
    used_km: float
    lifespan_km_low: float
    lifespan_km_high: float
    flag: ShoeFlag
    message: str


class ShoeReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: int = SCHEMA_VERSION
    as_of: dt.date
    overall_flag: ShoeFlag = ShoeFlag.GREEN
    pairs: list[ShoePairResult] = Field(default_factory=list)
    unassigned_km: float = 0
    alerts: list[str] = Field(default_factory=list)

    def recompute_overall(self) -> ShoeReport:
        self.overall_flag = worst([p.flag for p in self.pairs if p.active])
        return self
