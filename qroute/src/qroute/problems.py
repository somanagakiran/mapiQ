"""Problem definitions: routing (ordering) and placement (k-of-n selection)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 points, in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def distance_matrix(points: Sequence[Sequence[float]], detour_factor: float = 1.0) -> np.ndarray:
    """Pairwise great-circle distances (km) for ``[(lat, lng), ...]``."""
    n = len(points)
    d = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            d[i, j] = d[j, i] = haversine_km(*points[i], *points[j]) * detour_factor
    return d


# =============================================================== routing
@dataclass
class RoutingProblem:
    """Visit every node exactly once.

    ``round_trip=True`` gives a closed tour from ``start`` back to ``start``;
    otherwise an open path from ``start`` to ``end`` (default: last node).
    The matrix may be asymmetric (e.g. one-way streets); costs are read as
    ``costs[from, to]``.
    """

    costs: np.ndarray
    start: int = 0
    end: Optional[int] = None
    round_trip: bool = False
    names: list = field(default_factory=list)

    def __post_init__(self):
        self.costs = np.asarray(self.costs, dtype=float)
        n = self.n
        if self.costs.ndim != 2 or self.costs.shape != (n, n):
            raise ValueError("cost matrix must be square")
        if n < 2:
            raise ValueError("need at least two nodes")
        if not np.all(np.isfinite(self.costs)) or np.any(self.costs < 0):
            raise ValueError("costs must be finite and non-negative")
        if self.round_trip:
            self.end = self.start
        elif self.end is None:
            self.end = n - 1
        if not (0 <= self.start < n and 0 <= self.end < n):
            raise ValueError("start/end out of range")
        if not self.round_trip and self.start == self.end:
            raise ValueError("an open path needs distinct start and end")
        if not self.names:
            self.names = [f"node {i}" for i in range(n)]

    @classmethod
    def from_coordinates(cls, points, detour_factor: float = 1.0, **kwargs) -> "RoutingProblem":
        """Build from ``[(lat, lng), ...]`` using great-circle distances."""
        return cls(distance_matrix(points, detour_factor), **kwargs)

    @property
    def n(self) -> int:
        return len(self.costs)

    @property
    def free_nodes(self) -> list:
        """Nodes whose visiting order has to be decided."""
        return [i for i in range(self.n) if i not in (self.start, self.end)]

    def full_route(self, order: Sequence[int]) -> list:
        return [self.start, *order, self.end]

    def cost(self, route: Sequence[int]) -> float:
        return float(sum(self.costs[a, b] for a, b in zip(route[:-1], route[1:])))

    def is_valid(self, route: Sequence[int]) -> bool:
        if not route or route[0] != self.start or route[-1] != self.end:
            return False
        return sorted(route[1:-1]) == sorted(self.free_nodes)


# =============================================================== placement
@dataclass
class PlacementProblem:
    """Choose ``k`` of ``n`` candidate sites to maximise covered demand.

    A demand point ``d`` (weight ``w_d``, e.g. population) is covered when some
    chosen site is within ``radius`` of it (``travel[d, i] <= radius``).  This
    is the Maximal Covering Location Problem (Church & ReVelle, 1974), the
    textbook model for siting ambulances, fire stations and clinics.
    """

    travel: np.ndarray          # shape (n_demand, n_sites), e.g. minutes
    weights: np.ndarray         # shape (n_demand,)
    k: int
    radius: float
    site_names: list = field(default_factory=list)
    demand_names: list = field(default_factory=list)

    def __post_init__(self):
        self.travel = np.asarray(self.travel, dtype=float)
        self.weights = np.asarray(self.weights, dtype=float)
        if self.travel.ndim != 2:
            raise ValueError("travel must be a (n_demand, n_sites) matrix")
        if self.weights.shape != (self.travel.shape[0],):
            raise ValueError("one weight per demand point is required")
        if np.any(self.weights < 0) or not np.all(np.isfinite(self.travel)):
            raise ValueError("weights must be non-negative and travel finite")
        if not 1 <= self.k < self.n_sites:
            raise ValueError("need 1 <= k < number of sites")
        if self.radius <= 0:
            raise ValueError("radius must be positive")
        if not self.site_names:
            self.site_names = [f"site {i}" for i in range(self.n_sites)]
        if not self.demand_names:
            self.demand_names = [f"demand {d}" for d in range(len(self.weights))]

    @property
    def n_sites(self) -> int:
        return self.travel.shape[1]

    @property
    def cover(self) -> np.ndarray:
        """Boolean (n_demand, n_sites): site i covers demand d."""
        return self.travel <= self.radius

    def covered_weight(self, sites: Sequence[int]) -> float:
        if len(sites) == 0:
            return 0.0
        return float(self.weights[self.cover[:, list(sites)].any(axis=1)].sum())

    def coverage(self, sites: Sequence[int]) -> float:
        """Fraction of total demand covered."""
        total = self.weights.sum()
        return self.covered_weight(sites) / total if total else 0.0

    def mean_nearest(self, sites: Sequence[int]) -> float:
        """Demand-weighted travel to the nearest chosen site."""
        best = self.travel[:, list(sites)].min(axis=1)
        return float(best @ self.weights / self.weights.sum())

    def is_valid(self, sites: Sequence[int]) -> bool:
        s = list(sites)
        return len(s) == self.k == len(set(s)) and all(0 <= i < self.n_sites for i in s)
