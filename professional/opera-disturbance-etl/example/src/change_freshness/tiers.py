"""Bucketing the raw confidence score into a small ordinal scale."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
from numpy.typing import NDArray


class ConfidenceTier(IntEnum):
    NONE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3


@dataclass(frozen=True)
class TierThresholds:
    """Inclusive lower bounds of each tier on the raw confidence score."""

    low: int
    medium: int
    high: int

    def __post_init__(self) -> None:
        if not 0 < self.low < self.medium < self.high:
            raise ValueError(
                f"thresholds must satisfy 0 < low < medium < high, got {self}"
            )


# These follow the tiers used in production: 400 is where OPERA itself treats
# a disturbance as confirmed, and 1000 marks a strong, repeated signal.
DEFAULT_THRESHOLDS = TierThresholds(low=1, medium=400, high=1000)


def classify_tiers(
    confidence: NDArray[np.int16], thresholds: TierThresholds
) -> NDArray[np.uint8]:
    """Map each pixel's score to a ``ConfidenceTier`` value (no-data -> NONE)."""
    tiers = np.zeros(confidence.shape, dtype=np.uint8)
    tiers[confidence >= thresholds.low] = ConfidenceTier.LOW
    tiers[confidence >= thresholds.medium] = ConfidenceTier.MEDIUM
    tiers[confidence >= thresholds.high] = ConfidenceTier.HIGH
    return tiers
