"""Classical baselines and exact reference solvers.

Every quantum result in qroute is graded against these, so the comparison is
always explicit: greedy heuristics, local search and provably optimal answers.
"""
from __future__ import annotations

import itertools
import math
import time
from typing import Sequence

import numpy as np

from .problems import PlacementProblem, RoutingProblem

EXACT_ROUTING_LIMIT = 13      # free nodes for Held-Karp
EXACT_PLACEMENT_LIMIT = 2_000_000  # subsets enumerated


# =============================================================== routing
def nearest_neighbor(problem: RoutingProblem) -> list:
    c = problem.costs
    remaining = set(problem.free_nodes)
    route = [problem.start]
    while remaining:
        cur = route[-1]
        nxt = min(remaining, key=lambda j: (c[cur, j], j))
        route.append(nxt)
        remaining.remove(nxt)
    route.append(problem.end)
    return route


def two_opt(problem: RoutingProblem, route: Sequence[int], max_rounds: int = 500) -> list:
    """2-opt on the route interior; uses full re-evaluation so it is also
    correct for asymmetric cost matrices."""
    best = list(route)
    best_cost = problem.cost(best)
    symmetric = np.allclose(problem.costs, problem.costs.T)
    c = problem.costs
    n = len(best)
    for _ in range(max_rounds):
        improved = False
        for i in range(1, n - 2):
            for j in range(i + 1, n - 1):
                if symmetric:
                    a, b, x, y = best[i - 1], best[i], best[j], best[j + 1]
                    delta = c[a, x] + c[b, y] - c[a, b] - c[x, y]
                    if delta < -1e-12:
                        best[i:j + 1] = best[i:j + 1][::-1]
                        best_cost += delta
                        improved = True
                else:
                    cand = best[:i] + best[i:j + 1][::-1] + best[j + 1:]
                    cc = problem.cost(cand)
                    if cc < best_cost - 1e-12:
                        best, best_cost, improved = cand, cc, True
        if not improved:
            break
    return best


def brute_force_route(problem: RoutingProblem) -> list:
    best, best_cost = None, float("inf")
    for perm in itertools.permutations(problem.free_nodes):
        r = problem.full_route(perm)
        cc = problem.cost(r)
        if cc < best_cost:
            best, best_cost = r, cc
    return best


def held_karp(problem: RoutingProblem) -> list:
    """Exact shortest Hamiltonian path start -> all free nodes -> end."""
    free = problem.free_nodes
    k = len(free)
    if k <= 7:
        return brute_force_route(problem)
    if k > EXACT_ROUTING_LIMIT:
        raise ValueError(f"exact routing limited to {EXACT_ROUTING_LIMIT} free nodes")
    c = problem.costs
    full = 1 << k
    dp = np.full((full, k), np.inf)
    parent = np.full((full, k), -1, dtype=np.int64)
    for i, node in enumerate(free):
        dp[1 << i, i] = c[problem.start, node]
    sub = c[np.ix_(free, free)]
    for mask in range(1, full):
        row = dp[mask]
        for last in range(k):
            cur = row[last]
            if not np.isfinite(cur):
                continue
            for nxt in range(k):
                if (mask >> nxt) & 1:
                    continue
                nm = mask | (1 << nxt)
                val = cur + sub[last, nxt]
                if val < dp[nm, nxt]:
                    dp[nm, nxt] = val
                    parent[nm, nxt] = last
    final = dp[full - 1] + np.array([c[f, problem.end] for f in free])
    last = int(np.argmin(final))
    order, mask = [], full - 1
    while last != -1:
        order.append(free[last])
        prev = int(parent[mask, last])
        mask ^= 1 << last
        last = prev
    return problem.full_route(order[::-1])


def solve_routing(problem: RoutingProblem, method: str = "exact") -> dict:
    t0 = time.perf_counter()
    if method == "greedy":
        route = nearest_neighbor(problem)
    elif method == "2opt":
        route = two_opt(problem, nearest_neighbor(problem))
    elif method == "exact":
        route = held_karp(problem)
    else:
        raise ValueError(f"unknown method {method!r}")
    return {"method": method, "route": [int(x) for x in route], "cost": problem.cost(route),
            "runtime_ms": (time.perf_counter() - t0) * 1e3}


def routing_baselines(problem: RoutingProblem) -> dict:
    out = {m: solve_routing(problem, m) for m in ("greedy", "2opt")}
    if len(problem.free_nodes) <= EXACT_ROUTING_LIMIT:
        out["exact"] = solve_routing(problem, "exact")
    return out


# =============================================================== placement
def greedy_placement(problem: PlacementProblem) -> list:
    """Classic greedy max-coverage: (1 - 1/e)-approximation guarantee."""
    chosen: list = []
    for _ in range(problem.k):
        rest = [i for i in range(problem.n_sites) if i not in chosen]
        chosen.append(max(rest, key=lambda i: (problem.covered_weight(chosen + [i]),
                                                -problem.mean_nearest(chosen + [i]))))
    return sorted(chosen)


def exact_placement(problem: PlacementProblem) -> list:
    """Enumerate all k-subsets; ties broken by lower mean travel."""
    if math.comb(problem.n_sites, problem.k) > EXACT_PLACEMENT_LIMIT:
        raise ValueError("too many subsets for exact enumeration")
    cover = problem.cover
    w = problem.weights
    best, key = None, None
    for s in itertools.combinations(range(problem.n_sites), problem.k):
        covered = float(w[cover[:, s].any(axis=1)].sum())
        cand = (covered, -problem.mean_nearest(s))
        if key is None or cand > key:
            best, key = list(s), cand
    return best


def solve_placement(problem: PlacementProblem, method: str = "exact") -> dict:
    t0 = time.perf_counter()
    if method == "greedy":
        sites = greedy_placement(problem)
    elif method == "exact":
        sites = exact_placement(problem)
    else:
        raise ValueError(f"unknown method {method!r}")
    return {"method": method, "sites": [int(i) for i in sites],
            "covered_weight": problem.covered_weight(sites), "coverage": problem.coverage(sites),
            "mean_nearest": problem.mean_nearest(sites),
            "runtime_ms": (time.perf_counter() - t0) * 1e3}


def placement_baselines(problem: PlacementProblem) -> dict:
    out = {"greedy": solve_placement(problem, "greedy")}
    if math.comb(problem.n_sites, problem.k) <= EXACT_PLACEMENT_LIMIT:
        out["exact"] = solve_placement(problem, "exact")
    return out
