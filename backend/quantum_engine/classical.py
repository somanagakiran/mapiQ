"""Classical baselines: greedy, 2-opt local search and exact Held-Karp DP.

These are used both as honest benchmarks for the quantum solver and as the
outer loop of the hybrid solver.
"""
from __future__ import annotations

import itertools
import time
from typing import Sequence

import numpy as np

from .problem import RoutingProblem

EXACT_LIMIT = 13  # Held-Karp is O(n^2 2^n); fine up to ~13 free nodes in numpy.


def nearest_neighbor(problem: RoutingProblem) -> list[int]:
    d = problem.distances
    remaining = set(problem.free_nodes)
    route = [problem.start]
    while remaining:
        cur = route[-1]
        nxt = min(remaining, key=lambda j: d[cur, j])
        route.append(nxt)
        remaining.remove(nxt)
    route.append(problem.end)
    return route


def two_opt(problem: RoutingProblem, route: Sequence[int], max_rounds: int = 200) -> list[int]:
    """Classic 2-opt on the interior of the route (endpoints stay fixed)."""
    d = problem.distances
    best = list(route)
    n = len(best)
    for _ in range(max_rounds):
        improved = False
        for i in range(1, n - 2):
            for j in range(i + 1, n - 1):
                a, b, c, e = best[i - 1], best[i], best[j], best[j + 1]
                delta = d[a, c] + d[b, e] - d[a, b] - d[c, e]
                if delta < -1e-12:
                    best[i:j + 1] = reversed(best[i:j + 1])
                    improved = True
        if not improved:
            break
    return best


def brute_force(problem: RoutingProblem) -> list[int]:
    best, best_cost = None, float("inf")
    for perm in itertools.permutations(problem.free_nodes):
        r = problem.full_route(perm)
        c = problem.route_cost(r)
        if c < best_cost:
            best, best_cost = r, c
    return best


def held_karp(problem: RoutingProblem) -> list[int]:
    """Exact shortest Hamiltonian path start -> (free nodes) -> end."""
    free = problem.free_nodes
    k = len(free)
    if k <= 7:
        return brute_force(problem)
    d = problem.distances
    full = 1 << k
    INF = float("inf")
    dp = np.full((full, k), INF)
    parent = np.full((full, k), -1, dtype=int)
    for i, node in enumerate(free):
        dp[1 << i, i] = d[problem.start, node]
    for mask in range(1, full):
        for last in range(k):
            if not (mask >> last) & 1:
                continue
            cur = dp[mask, last]
            if cur == INF:
                continue
            for nxt in range(k):
                if (mask >> nxt) & 1:
                    continue
                nm = mask | (1 << nxt)
                val = cur + d[free[last], free[nxt]]
                if val < dp[nm, nxt]:
                    dp[nm, nxt] = val
                    parent[nm, nxt] = last
    final = dp[full - 1] + np.array([d[f, problem.end] for f in free])
    last = int(np.argmin(final))
    order, mask = [], full - 1
    while last != -1:
        order.append(free[last])
        prev = parent[mask, last]
        mask ^= 1 << last
        last = prev
    return problem.full_route(order[::-1])


def solve_classical(problem: RoutingProblem, method: str = "best") -> dict:
    """Run one classical method and return a uniform result dict."""
    t0 = time.perf_counter()
    if method == "greedy":
        route = nearest_neighbor(problem)
    elif method == "2opt":
        route = two_opt(problem, nearest_neighbor(problem))
    elif method == "exact":
        if len(problem.free_nodes) > EXACT_LIMIT:
            raise ValueError(f"exact solver limited to {EXACT_LIMIT} free stops")
        route = held_karp(problem)
    elif method == "best":
        if len(problem.free_nodes) <= EXACT_LIMIT:
            return solve_classical(problem, "exact")
        return solve_classical(problem, "2opt")
    else:
        raise ValueError(f"unknown classical method {method!r}")
    return {
        "method": method,
        "route": [int(x) for x in route],
        "cost_km": problem.route_cost(route),
        "runtime_ms": (time.perf_counter() - t0) * 1000,
    }


def benchmark(problem: RoutingProblem) -> dict:
    """All classical baselines side by side."""
    out = {m: solve_classical(problem, m) for m in ("greedy", "2opt")}
    if len(problem.free_nodes) <= EXACT_LIMIT:
        out["exact"] = solve_classical(problem, "exact")
    return out
