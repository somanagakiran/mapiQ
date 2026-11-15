"""Two ways to put a routing problem on qubits.

``OneHotEncoding``  (k^2 qubits, polynomial gate count)
    Textbook permutation QUBO: x[i,p] = node i at slot p, penalties enforce a
    valid permutation.  Cost layer = exp(-i*gamma*H_Ising) with Z/ZZ terms.
    Default mixer is the constraint-preserving ring-XY mixer started from a
    product of W states (one per node row), so every node always occupies
    exactly one slot (Hadfield et al., 2019).

``CompactEncoding`` (ceil(log2 k!) qubits)
    Qubit-efficient encoding: each basis state is the Lehmer code (index in
    the factorial number system) of a permutation.  6 stops -> 5 qubits,
    9 stops -> 13 qubits, and *every* shot is a valid route.  The cost layer is
    a diagonal unitary compiled from the table of route costs, so its gate
    count grows exponentially -- it demonstrates qubit-efficiency, not a
    scalable speed-up.  (cf. Glos et al., "Space-efficient binary optimization
    for variational quantum computing", npj QI 2022.)
"""
from __future__ import annotations

import itertools
import math
from typing import Optional

import numpy as np

from .problem import RoutingProblem
from .qubo import RoutingQUBO

ONEHOT_MAX_FREE = 4     # 16 qubits
COMPACT_MAX_FREE = 7    # 7! = 5040 -> 13 qubits


def lehmer_to_perm(index: int, items: list) -> list:
    """index in [0, k!) -> permutation of ``items`` (factorial number system)."""
    pool = list(items)
    out = []
    for r in range(len(pool), 0, -1):
        f = math.factorial(r - 1)
        d, index = divmod(index, f)
        out.append(pool.pop(d))
    return out


def perm_to_lehmer(perm: list, items: list) -> int:
    pool = list(items)
    index = 0
    for r, x in zip(range(len(pool), 0, -1), perm):
        d = pool.index(x)
        index += d * math.factorial(r - 1)
        pool.pop(d)
    return index


class Encoding:
    name = "base"
    mixer = "x"

    def __init__(self, problem: RoutingProblem):
        self.problem = problem
        self.free = problem.free_nodes
        self.k = len(self.free)
        if self.k < 1:
            raise ValueError("nothing to optimise: no free stops")

    num_qubits: int
    E: np.ndarray            # energy of every basis state (normalised units)

    # -- interface -------------------------------------------------------
    def decode(self, state: int) -> Optional[list]:
        raise NotImplementedError

    def initial_state(self) -> np.ndarray:
        dim = 1 << self.num_qubits
        return np.full(dim, 1 / math.sqrt(dim), dtype=complex)

    def apply_initial(self, qc):
        qc.h(range(self.num_qubits))

    def apply_cost(self, qc, gamma):
        raise NotImplementedError

    def xy_pairs(self) -> list:
        return []

    def valid_routes(self):
        """(state, route) for the canonical state of every valid route."""
        raise NotImplementedError

    def marginal_decode(self, counts: dict) -> Optional[list]:
        return None

    def describe(self) -> dict:
        return {"name": self.name, "num_qubits": self.num_qubits, "mixer": self.mixer,
                "free_stops": self.k, "valid_routes": math.factorial(self.k),
                "hilbert_space": 1 << self.num_qubits}

    # -- shared helpers --------------------------------------------------
    def valid_states(self) -> np.ndarray:
        """Every basis state that decodes to a valid route."""
        return np.array([s for s, _ in self.valid_routes()], dtype=np.int64)

    def optimal_states(self, optimal_cost: float) -> np.ndarray:
        """Every basis state that decodes to an optimal route."""
        return np.array([s for s, r in self.valid_routes()
                         if self.problem.route_cost(r) <= optimal_cost + 1e-9], dtype=np.int64)

    def best_valid_cost(self) -> float:
        return min(self.problem.route_cost(r) for _, r in self.valid_routes())


class OneHotEncoding(Encoding):
    name = "onehot"

    def __init__(self, problem: RoutingProblem, penalty_factor: float = 2.0, mixer: str = "xy"):
        super().__init__(problem)
        if self.k > ONEHOT_MAX_FREE:
            raise ValueError(f"one-hot encoding supports up to {ONEHOT_MAX_FREE} free stops "
                             f"({ONEHOT_MAX_FREE ** 2} qubits); got {self.k}")
        if mixer not in ("x", "xy"):
            raise ValueError("mixer must be 'x' or 'xy'")
        self.mixer = mixer
        self.qubo = RoutingQUBO.build(problem, penalty_factor)
        self.num_qubits = self.qubo.num_qubits
        self.E = self.qubo.energy_vector()

    def decode(self, state):
        return self.qubo.decode(state)

    def valid_routes(self):
        return self.qubo.feasible_states()

    def marginal_decode(self, counts):
        return self.qubo.marginal_decode(counts)

    def xy_pairs(self):
        if self.mixer != "xy":
            return []
        k, pairs = self.k, []
        for i in range(k):
            ring = [self.qubo.qubit(i, p) for p in range(k)]
            pairs.extend((ring[p], ring[p + 1]) for p in range(k - 1))
            if k > 2:
                pairs.append((ring[k - 1], ring[0]))
        return pairs

    def _w_vector(self):
        k = self.k
        v = np.zeros(1 << k)
        for p in range(k):
            v[1 << p] = 1 / math.sqrt(k)
        return v

    def initial_state(self):
        if self.mixer == "x":
            return super().initial_state()
        # product of W states: uniform over "every node in exactly one slot"
        dim = 1 << self.num_qubits
        psi = np.zeros(dim, dtype=complex)
        for slots in itertools.product(range(self.k), repeat=self.k):
            psi[sum(1 << self.qubo.qubit(i, p) for i, p in enumerate(slots))] = 1.0
        return psi / np.linalg.norm(psi)

    def apply_initial(self, qc):
        if self.mixer == "x":
            qc.h(range(self.num_qubits))
            return
        from qiskit.circuit.library import StatePreparation
        w = self._w_vector()
        for i in range(self.k):
            qc.append(StatePreparation(w, label="W"), [self.qubo.qubit(i, p) for p in range(self.k)])

    def apply_cost(self, qc, gamma):
        from qiskit.circuit.library import PauliEvolutionGate
        qc.append(PauliEvolutionGate(self.qubo.to_sparse_pauli_op(), time=gamma, label="U_C"),
                  range(self.num_qubits))

    def describe(self):
        d = super().describe()
        d.update({"penalty": self.qubo.penalty, "km_per_unit": self.qubo.scale,
                  "pauli_terms": len(self.qubo.to_sparse_pauli_op()),
                  "gate_scaling": "polynomial (O(k^3) ZZ terms)"})
        return d


class CompactEncoding(Encoding):
    name = "compact"
    mixer = "x"

    def __init__(self, problem: RoutingProblem):
        super().__init__(problem)
        if self.k > COMPACT_MAX_FREE:
            raise ValueError(f"compact encoding supports up to {COMPACT_MAX_FREE} free stops; got {self.k}")
        self.M = math.factorial(self.k)
        self.num_qubits = max(1, math.ceil(math.log2(self.M))) if self.M > 1 else 1
        dim = 1 << self.num_qubits
        self.routes = [problem.full_route(lehmer_to_perm(i, self.free)) for i in range(self.M)]
        costs = np.array([problem.route_cost(r) for r in self.routes])
        # Standardise so gamma has a problem-independent scale.  Shifts are a
        # global phase; only the spread matters.
        spread = costs.std() or 1.0
        self.unit_km = float(spread)
        z = (costs - costs.mean()) / spread
        # Padding states (index >= k!) alias onto valid routes via modulo, so
        # every measurement outcome is a valid route.
        self.E = z[np.arange(dim) % self.M]

    def decode(self, state):
        return self.routes[state % self.M]

    def valid_routes(self):
        # include padding aliases: every basis state is a valid route
        return [(s, self.routes[s % self.M]) for s in range(1 << self.num_qubits)]

    def apply_cost(self, qc, gamma):
        from qiskit.circuit.library import DiagonalGate
        phases = np.exp(-1j * float(gamma) * self.E)
        qc.append(DiagonalGate(phases.tolist()), range(self.num_qubits))

    def describe(self):
        d = super().describe()
        d.update({"padding_states": (1 << self.num_qubits) - self.M,
                  "km_per_unit": self.unit_km,
                  "gate_scaling": "exponential (diagonal unitary from cost table)"})
        return d


def make_encoding(problem: RoutingProblem, name: str = "auto", mixer: str = "xy",
                  penalty_factor: float = 2.0) -> Encoding:
    k = len(problem.free_nodes)
    if name == "auto":
        name = "compact" if k <= COMPACT_MAX_FREE else "none"
    if name == "compact":
        return CompactEncoding(problem)
    if name == "onehot":
        return OneHotEncoding(problem, penalty_factor, mixer)
    raise ValueError(f"no quantum encoding fits {k} free stops; use the hybrid solver")
