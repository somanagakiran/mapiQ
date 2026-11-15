"""Routing problem definition, geo helpers and transport profiles."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np

EARTH_RADIUS_KM = 6371.0088

# Average speeds (km/h) and congestion multipliers per transport mode.
TRANSPORT_PROFILES = {
    "driving": {"speed_kmh": 40.0, "traffic_factor": 1.25, "detour_factor": 1.30},
    "cycling": {"speed_kmh": 15.0, "traffic_factor": 1.05, "detour_factor": 1.20},
    "walking": {"speed_kmh": 5.0, "traffic_factor": 1.00, "detour_factor": 1.15},
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 points in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def haversine_matrix(locations: Sequence[dict], detour_factor: float = 1.0) -> np.ndarray:
    n = len(locations)
    d = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            km = haversine_km(locations[i]["lat"], locations[i]["lng"],
                              locations[j]["lat"], locations[j]["lng"]) * detour_factor
            d[i, j] = d[j, i] = km
    return d


@dataclass
class RoutingProblem:
    """Visit every location exactly once.

    * ``round_trip=True``  -> closed tour starting and ending at ``start``.
    * ``round_trip=False`` -> open path from ``start`` to ``end``.
    """

    distances: np.ndarray
    start: int = 0
    end: Optional[int] = None
    round_trip: bool = False
    names: list = field(default_factory=list)

    def __post_init__(self):
        self.distances = np.asarray(self.distances, dtype=float)
        n = self.n
        if self.distances.shape != (n, n):
            raise ValueError("distance matrix must be square")
        if n < 2:
            raise ValueError("need at least two locations")
        if not np.all(np.isfinite(self.distances)) or np.any(self.distances < 0):
            raise ValueError("distances must be finite and non-negative")
        if self.round_trip:
            self.end = self.start
        elif self.end is None:
            self.end = n - 1
        if not (0 <= self.start < n and 0 <= self.end < n):
            raise ValueError("start/end index out of range")
        if not self.round_trip and self.start == self.end:
            raise ValueError("open path needs distinct start and end")
        if not self.names:
            self.names = [f"Stop {i}" for i in range(n)]

    @property
    def n(self) -> int:
        return len(self.distances)

    @property
    def free_nodes(self) -> list[int]:
        """Nodes whose visiting order must be decided."""
        fixed = {self.start, self.end}
        return [i for i in range(self.n) if i not in fixed]

    def route_cost(self, route: Sequence[int]) -> float:
        """Length of a full route (list of node indices, start..end)."""
        return float(sum(self.distances[a, b] for a, b in zip(route[:-1], route[1:])))

    def full_route(self, order: Sequence[int]) -> list[int]:
        """Wrap an ordering of the free nodes with the fixed endpoints."""
        return [self.start, *order, self.end]

    def is_valid_route(self, route: Sequence[int]) -> bool:
        if not route or route[0] != self.start or route[-1] != self.end:
            return False
        inner = list(route[1:-1])
        return sorted(inner) == sorted(self.free_nodes)


def travel_minutes(km: float, transport: str, traffic: bool) -> float:
    prof = TRANSPORT_PROFILES.get(transport, TRANSPORT_PROFILES["driving"])
    factor = prof["traffic_factor"] if traffic else 1.0
    return km / prof["speed_kmh"] * 60.0 * factor
