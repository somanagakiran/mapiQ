"""Hybrid quantum-classical solver: Quantum Large Neighbourhood Search (Q-LNS).

Today's devices can't hold a 20-stop route in one circuit (the one-hot
encoding alone would need 324 qubits).  Q-LNS keeps every circuit small:

1. Build an initial route classically (nearest neighbour).
2. Slide a window of ``w`` consecutive interior stops along the route.  The
   stops just before and after the window stay fixed, so re-ordering the
   window is itself a fixed-endpoint routing problem (5 qubits for w = 4 with
   the compact encoding).
3. Solve the window with QAOA on the selected device; accept the new order if
   it shortens the whole route.
4. Repeat sweeps until no window improves.

Each window is also solved by brute force (cheap for w <= 5), so we can report
honestly how often QAOA found the window's true optimum.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

import numpy as np

from .classical import brute_force, nearest_neighbor, two_opt
from .problem import RoutingProblem
from .qaoa import QAOAConfig, solve_qaoa


def _segment_problem(problem: RoutingProblem, route: list, ws: int, w: int, m: int):
    """Window of ``w`` blocks of ``m`` consecutive stops between two anchors.

    Returns a sub-problem whose node 0 / w+1 are the anchors and nodes 1..w are
    blocks.  Cost x->y = distance from the last stop of x to the first stop of
    y (directional), so permuting blocks = an or-opt / 3-opt segment exchange.
    """
    a = route[ws]
    blocks = [route[ws + 1 + j * m: ws + 1 + (j + 1) * m] for j in range(w)]
    b = route[ws + 1 + w * m]
    items = [[a], *blocks, [b]]
    d = problem.distances
    D = np.array([[0.0 if x is y else d[x[-1], y[0]] for y in items] for x in items])
    internal = sum(problem.route_cost(blk) for blk in blocks)
    return RoutingProblem(D, start=0, end=w + 1), blocks, internal


def solve_hybrid(problem: RoutingProblem, cfg: QAOAConfig, device, window: int = 4,
                 max_sweeps: int = 6, stride: int = 1, classical_moves: bool = True,
                 progress: Optional[Callable[[dict], None]] = None) -> dict:
    """Alternate classical 2-opt (long-range reversals) with quantum
    multi-scale segment re-ordering (block size 1, 2, 3 stops).  Gains from
    each are tracked separately so the quantum contribution is measured."""
    t0 = time.perf_counter()
    emit = progress or (lambda _: None)
    max_w = 4 if cfg.encoding == "onehot" else 5
    window = int(min(max(window, 2), max_w))
    route = nearest_neighbor(problem)
    initial_cost = problem.route_cost(route)
    windows_log = []
    trace = [{"cost_km": initial_cost, "by": "greedy"}]
    hits = calls = 0
    qubits_used = 0
    gain = {"classical_km": 0.0, "quantum_km": 0.0}
    stale = 0
    scales = [1, 2, 3]

    for sweep in range(max_sweeps):
        if classical_moves:
            before_c = problem.route_cost(route)
            route = two_opt(problem, route)
            delta = before_c - problem.route_cost(route)
            if delta > 1e-9:
                gain["classical_km"] += delta
                trace.append({"cost_km": problem.route_cost(route), "by": "2-opt"})
        m = scales[sweep % len(scales)]
        improved_any = False
        last_start = len(route) - window * m - 2
        if last_start < 0:
            stale += 1
            if stale >= len(scales):
                break
            continue
        starts = list(range(0, last_start + 1, stride))
        if starts[-1] != last_start:
            starts.append(last_start)
        for ws in starts:
            sub, blocks, internal = _segment_problem(problem, route, ws, window, m)
            nodes = route[ws: ws + window * m + 2]
            exact_cost = sub.route_cost(brute_force(sub))
            before = sub.route_cost(list(range(window + 2)))
            emit({"stage": "hybrid", "sweep": sweep + 1, "block_size": m, "window_start": ws,
                  "windows_done": len(windows_log), "windows_planned": len(starts),
                  "current_cost_km": problem.route_cost(route), "trace": trace[-300:],
                  "gain": dict(gain)})
            res = solve_qaoa(sub, cfg, device, optimal_cost=exact_cost)
            calls += 1
            qubits_used = max(qubits_used, res["num_qubits"])
            q_route = res["route"]
            after = res["cost_km"] if q_route else before
            hit = q_route is not None and after <= exact_cost + 1e-9
            hits += int(hit)
            accepted = q_route is not None and after < before - 1e-9
            if accepted:
                inner = [x for i in q_route[1:-1] for x in blocks[i - 1]]
                route[ws + 1: ws + 1 + len(inner)] = inner
                improved_any = True
                gain["quantum_km"] += before - after
                trace.append({"cost_km": problem.route_cost(route), "by": "QAOA"})
            windows_log.append({
                "sweep": sweep + 1, "start": ws, "block_size": m, "nodes": [int(x) for x in nodes],
                "qubits": res["num_qubits"], "before_km": before, "after_km": after,
                "window_optimum_km": exact_cost, "qaoa_found_optimum": hit,
                "accepted": accepted, "optimal_rate": res["optimal_rate"],
                "amplification": res["amplification"],
            })
        stale = 0 if improved_any else stale + 1
        if stale >= len(scales):
            break

    cost = problem.route_cost(route)
    return {
        "solver": "hybrid",
        "route": [int(x) for x in route],
        "cost_km": cost,
        "initial_route_cost_km": initial_cost,
        "improvement_pct": (initial_cost - cost) / initial_cost * 100 if initial_cost else 0.0,
        "windows": windows_log,
        "trace": trace,
        "gain": gain,
        "classical_moves": classical_moves,
        "window_size": window,
        "max_qubits_per_circuit": qubits_used,
        "qaoa_calls": calls,
        "qaoa_window_success_rate": (hits / calls) if calls else None,
        "device": device.describe(),
        "config": dict(cfg.__dict__),
        "timing_ms": {"total": (time.perf_counter() - t0) * 1000},
    }
