"""Quantum Large Neighbourhood Search (Q-LNS) for routes too big for one circuit.

The route is cut into blocks of ``m`` consecutive stops (m = 1, 2, 3 in
turn).  A window of ``w`` blocks between two fixed anchors is a small
routing problem over the blocks -- cost from block x to block y is the travel
from the last stop of x to the first stop of y -- so re-ordering blocks is an
or-opt / 3-opt style segment exchange.  Each window is solved with QAOA
(compact encoding: 5 qubits for w = 4, 7 qubits for w = 5).  Optionally the
loop alternates with classical 2-opt; the km saved by each side is recorded
separately so the quantum contribution is measured, not assumed.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

import numpy as np

from .classical import brute_force_route, nearest_neighbor, two_opt
from .problems import RoutingProblem
from .solver import QAOASolver


@dataclass
class QLNSResult:
    route: list
    cost: float
    initial_cost: float
    quantum_gain: float
    classical_gain: float
    qaoa_calls: int
    window_success_rate: Optional[float]
    max_qubits: int
    trace: list
    windows: list
    timing_ms: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)


def _block_window(problem: RoutingProblem, route, ws, w, m):
    blocks = [route[ws + 1 + j * m: ws + 1 + (j + 1) * m] for j in range(w)]
    items = [[route[ws]], *blocks, [route[ws + 1 + w * m]]]
    c = problem.costs
    D = np.array([[0.0 if a is b else c[a[-1], b[0]] for b in items] for a in items])
    return RoutingProblem(D, start=0, end=w + 1), blocks


def solve_qlns(problem: RoutingProblem, solver: Optional[QAOASolver] = None, sampler=None,
               window: int = 4, classical_moves: bool = True, max_sweeps: int = 6,
               progress: Optional[Callable] = None) -> QLNSResult:
    t0 = time.perf_counter()
    emit = progress or (lambda _: None)
    solver = solver or QAOASolver(restarts=2, maxiter=150, shots=1024)
    window = int(min(max(window, 2), 5))
    route = nearest_neighbor(problem)
    initial = problem.cost(route)
    trace = [{"cost": initial, "by": "greedy"}]
    windows, gain = [], {"quantum": 0.0, "classical": 0.0}
    calls = hits = max_q = stale = 0
    scales = (1, 2, 3)

    for sweep in range(max_sweeps):
        if classical_moves:
            before = problem.cost(route)
            route = two_opt(problem, route)
            if before - problem.cost(route) > 1e-9:
                gain["classical"] += before - problem.cost(route)
                trace.append({"cost": problem.cost(route), "by": "2-opt"})
        m = scales[sweep % len(scales)]
        last = len(route) - window * m - 2
        improved = False
        for ws in range(0, max(last + 1, 0)):
            sub, blocks = _block_window(problem, route, ws, window, m)
            exact = sub.cost(brute_force_route(sub))
            before = sub.cost(list(range(window + 2)))
            emit({"stage": "qlns", "sweep": sweep + 1, "block": m, "window": ws,
                  "cost": problem.cost(route), "trace": trace[-300:]})
            res = solver.solve(sub, sampler=sampler)
            calls += 1
            max_q = max(max_q, res.encoding["num_qubits"])
            after = res.objective
            hit = after <= exact + 1e-9
            hits += hit
            accepted = after < before - 1e-9
            if accepted:
                inner = [x for i in res.solution[1:-1] for x in blocks[i - 1]]
                route[ws + 1: ws + 1 + len(inner)] = inner
                gain["quantum"] += before - after
                trace.append({"cost": problem.cost(route), "by": "QAOA"})
                improved = True
            windows.append({"sweep": sweep + 1, "block": m, "start": ws,
                            "qubits": res.encoding["num_qubits"], "before": before, "after": after,
                            "window_optimum": exact, "qaoa_found_optimum": bool(hit),
                            "accepted": bool(accepted), "optimal_rate": res.optimal_rate,
                            "amplification": res.amplification})
        stale = 0 if improved else stale + 1
        if stale >= len(scales):
            break

    return QLNSResult(route=[int(x) for x in route], cost=problem.cost(route), initial_cost=initial,
                      quantum_gain=gain["quantum"], classical_gain=gain["classical"],
                      qaoa_calls=calls, window_success_rate=hits / calls if calls else None,
                      max_qubits=max_q, trace=trace, windows=windows,
                      timing_ms={"total": (time.perf_counter() - t0) * 1e3})
