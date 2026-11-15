"""Encodings: how a problem is written onto qubits.

Each encoding provides
* ``num_qubits``
* ``hamiltonian`` -- the diagonal cost operator used in the QAOA circuit
* ``train_diagonal`` -- that operator's diagonal (what the optimiser sees)
* ``initial_circuit()`` / ``initial_statevector()`` and the mixer
* ``decode(state)`` -> solution (or ``None`` if the bitstring is invalid)
* ``objective(solution)`` -> true score to *minimise* (graded classically)

=================  ===============  =========================  =================
encoding           qubits           every shot valid?          cost-gate scaling
=================  ===============  =========================  =================
CompactRouting     ceil(log2 k!)    yes (aliased padding)      exponential table
OneHotRouting      k^2              rows yes (XY), cols no     polynomial (ZZ)
Placement          n sites          yes (Dicke + XY)           polynomial (ZZ)
=================  ===============  =========================  =================
"""
from __future__ import annotations

import itertools
import math
from typing import Optional

import numpy as np

from .circuits import (apply_xy_mixer, dicke_state, dicke_vector, diagonal_to_pauli,
                       pauli_diagonal, quadratic_to_pauli, ring_pairs)
from .problems import PlacementProblem, RoutingProblem


def lehmer_to_perm(index: int, items) -> list:
    """Index in [0, k!) -> permutation of ``items`` (factorial number system)."""
    pool, out = list(items), []
    for r in range(len(pool), 0, -1):
        d, index = divmod(index, math.factorial(r - 1))
        out.append(pool.pop(d))
    return out


def perm_to_lehmer(perm, items) -> int:
    pool, index = list(items), 0
    for r, x in zip(range(len(pool), 0, -1), perm):
        d = pool.index(x)
        index += d * math.factorial(r - 1)
        pool.pop(d)
    return index


class Encoding:
    name = "base"
    mixer = "x"
    num_qubits: int
    problem: object

    # ----- to implement
    def decode(self, state: int):
        raise NotImplementedError

    def objective(self, solution) -> float:
        raise NotImplementedError

    def valid_states(self):
        """Iterate ``(state, solution)`` over every valid basis state."""
        raise NotImplementedError

    # ----- defaults
    def xy_pairs(self) -> list:
        return []

    def initial_statevector(self) -> np.ndarray:
        dim = 1 << self.num_qubits
        return np.full(dim, 1 / math.sqrt(dim), dtype=complex)

    def initial_circuit(self):
        from qiskit import QuantumCircuit
        qc = QuantumCircuit(self.num_qubits)
        qc.h(range(self.num_qubits))
        return qc

    def apply_mixer(self, qc, beta):
        if self.mixer == "x":
            qc.rx(2 * beta, range(self.num_qubits))
        else:
            apply_xy_mixer(qc, self.xy_pairs(), beta)

    def describe(self) -> dict:
        return {"name": self.name, "num_qubits": self.num_qubits, "mixer": self.mixer,
                "pauli_terms": len(self.hamiltonian)}

    def _set_hamiltonian(self, op):
        self.hamiltonian = op
        self.train_diagonal = pauli_diagonal(op)


# =============================================================== routing
class CompactRouting(Encoding):
    """Lehmer-code encoding: basis state s <-> permutation number s mod k!.

    ``max_terms`` truncates the Walsh expansion of the cost table: fewer
    gates, approximate landscape.  The true route cost is always used to
    grade the samples.
    """

    name = "compact"
    MAX_FREE = 7

    def __init__(self, problem: RoutingProblem, max_terms: Optional[int] = None):
        self.problem = problem
        self.free = problem.free_nodes
        self.k = len(self.free)
        if self.k < 2:
            raise ValueError("need at least two free nodes to optimise")
        if self.k > self.MAX_FREE:
            raise ValueError(f"compact encoding supports up to {self.MAX_FREE} free nodes")
        self.M = math.factorial(self.k)
        self.num_qubits = max(1, math.ceil(math.log2(self.M)))
        self.routes = [problem.full_route(lehmer_to_perm(i, self.free)) for i in range(self.M)]
        costs = np.array([problem.cost(r) for r in self.routes])
        spread = costs.std() or 1.0
        self.cost_unit = float(spread)
        table = ((costs - costs.mean()) / spread)[np.arange(1 << self.num_qubits) % self.M]
        op, kept = diagonal_to_pauli(table, max_terms=max_terms)
        self.spectral_weight_kept = kept
        self._set_hamiltonian(op)

    def decode(self, state):
        return self.routes[state % self.M]

    def objective(self, route):
        return self.problem.cost(route)

    def valid_states(self):
        for s in range(1 << self.num_qubits):
            yield s, self.routes[s % self.M]

    def describe(self):
        d = super().describe()
        d.update({"valid_solutions": self.M, "padding_states": (1 << self.num_qubits) - self.M,
                  "spectral_weight_kept": self.spectral_weight_kept,
                  "gate_scaling": "exponential (Walsh expansion of the cost table)"})
        return d


class OneHotRouting(Encoding):
    """Permutation matrix encoding: x[i,p] = node i at position p (k^2 qubits).

    With ``mixer='xy'`` each node row starts in a W state and the ring-XY
    mixer keeps it one-hot (Hadfield et al. 2019); the column constraint is
    enforced by a penalty.
    """

    name = "onehot"
    MAX_FREE = 4

    def __init__(self, problem: RoutingProblem, penalty: float = 2.0, mixer: str = "xy"):
        if mixer not in ("x", "xy"):
            raise ValueError("mixer must be 'x' or 'xy'")
        self.problem = problem
        self.free = problem.free_nodes
        self.k = k = len(self.free)
        if k < 2:
            raise ValueError("need at least two free nodes to optimise")
        if k > self.MAX_FREE:
            raise ValueError(f"one-hot encoding supports up to {self.MAX_FREE} free nodes")
        self.mixer = mixer
        self.num_qubits = k * k
        sub = [problem.start, problem.end, *self.free]
        self.scale = float(problem.costs[np.ix_(sub, sub)].max()) or 1.0
        D = problem.costs / self.scale
        lin = np.zeros(k * k)
        quad: dict = {}

        def q(i, p):
            return i * k + p

        def add(a, b, v):
            key = (min(a, b), max(a, b))
            quad[key] = quad.get(key, 0.0) + v

        s, e = problem.start, problem.end
        for i, fi in enumerate(self.free):
            lin[q(i, 0)] += D[s, fi]
            lin[q(i, k - 1)] += D[fi, e]
        for p in range(k - 1):
            for i, fi in enumerate(self.free):
                for j, fj in enumerate(self.free):
                    if i != j:
                        add(q(i, p), q(j, p + 1), D[fi, fj])
        A = float(penalty)
        groups = [[q(i, p) for p in range(k)] for i in range(k)] + \
                 [[q(i, p) for i in range(k)] for p in range(k)]
        for g in groups:
            for a in g:
                lin[a] -= A
            for x, y in itertools.combinations(g, 2):
                add(x, y, 2 * A)
        self.penalty = A
        self._set_hamiltonian(quadratic_to_pauli(k * k, lin, quad))

    def qubit(self, i, p):
        return i * self.k + p

    def decode(self, state):
        k = self.k
        x = np.array([(state >> b) & 1 for b in range(k * k)]).reshape(k, k)
        if not (np.all(x.sum(0) == 1) and np.all(x.sum(1) == 1)):
            return None
        return self.problem.full_route([self.free[int(np.argmax(x[:, p]))] for p in range(k)])

    def encode(self, route) -> int:
        return sum(1 << self.qubit(self.free.index(node), p) for p, node in enumerate(route[1:-1]))

    def objective(self, route):
        return self.problem.cost(route)

    def valid_states(self):
        for perm in itertools.permutations(self.free):
            r = self.problem.full_route(perm)
            yield self.encode(r), r

    def xy_pairs(self):
        if self.mixer != "xy":
            return []
        return [p for i in range(self.k) for p in ring_pairs([self.qubit(i, j) for j in range(self.k)])]

    def initial_statevector(self):
        if self.mixer == "x":
            return super().initial_statevector()
        psi = np.zeros(1 << self.num_qubits, dtype=complex)
        for slots in itertools.product(range(self.k), repeat=self.k):
            psi[sum(1 << self.qubit(i, p) for i, p in enumerate(slots))] = 1.0
        return psi / np.linalg.norm(psi)

    def initial_circuit(self):
        if self.mixer == "x":
            return super().initial_circuit()
        from qiskit import QuantumCircuit
        qc = QuantumCircuit(self.num_qubits)
        w = dicke_state(self.k, 1)
        for i in range(self.k):
            qc.compose(w, [self.qubit(i, p) for p in range(self.k)], inplace=True)
        return qc

    def marginal_decode(self, counts: dict):
        """Most likely permutation from per-qubit marginals (Hungarian)."""
        from scipy.optimize import linear_sum_assignment
        k, total = self.k, sum(counts.values())
        if not total:
            return None
        M = np.zeros(k * k)
        for s, c in counts.items():
            M += c * np.array([(s >> b) & 1 for b in range(k * k)], dtype=float)
        rows, cols = linear_sum_assignment(-(M / total).reshape(k, k))
        order = [None] * k
        for i, p in zip(rows, cols):
            order[p] = self.free[i]
        return self.problem.full_route(order)

    def describe(self):
        d = super().describe()
        d.update({"valid_solutions": math.factorial(self.k), "penalty": self.penalty,
                  "gate_scaling": "polynomial (Z/ZZ terms)"})
        return d


# =============================================================== placement
class Placement(Encoding):
    """One qubit per candidate site; |1> = open a station there.

    Starts in the Dicke state |D^n_k> and mixes with a ring-XY mixer, so every
    shot opens exactly k sites.  The cost operator is either

    * ``'pairwise'`` (default): second-order Bonferroni approximation of
      coverage, -(sum_i cov_i x_i - sum_{i<j} overlap_ij x_i x_j): only Z/ZZ
      terms, polynomial gate count -- hardware friendly;
    * ``'exact'``: Walsh expansion of the true coverage table (exponential).

    Samples are always graded with the *exact* coverage.
    """

    name = "placement"
    mixer = "xy"

    def __init__(self, problem: PlacementProblem, cost: str = "pairwise",
                 max_terms: Optional[int] = None):
        if cost not in ("pairwise", "exact"):
            raise ValueError("cost must be 'pairwise' or 'exact'")
        if problem.n_sites > 20:
            raise ValueError("placement encoding supports up to 20 sites")
        self.problem = problem
        self.cost = cost
        self.num_qubits = n = problem.n_sites
        total = problem.weights.sum() or 1.0
        C = problem.cover.astype(float)
        w = problem.weights / total
        if cost == "pairwise":
            lin = -(w @ C)
            quad = {(i, j): float(w @ (C[:, i] * C[:, j]))
                    for i in range(n) for j in range(i + 1, n)}
            self._set_hamiltonian(quadratic_to_pauli(n, lin, quad))
        else:
            states = np.arange(1 << n, dtype=np.int64)
            bits = ((states[:, None] >> np.arange(n)) & 1).astype(bool)
            covered = (bits[:, None, :] & problem.cover[None, :, :]).any(axis=2)
            op, kept = diagonal_to_pauli(-(covered.astype(float) @ w), max_terms=max_terms)
            self._set_hamiltonian(op)

    def decode(self, state):
        sites = [i for i in range(self.num_qubits) if (state >> i) & 1]
        return sites if len(sites) == self.problem.k else None

    def objective(self, sites):
        # minimise: -(covered demand), tie-break on mean travel (tiny weight)
        p = self.problem
        return -p.covered_weight(sites) + 1e-9 * p.mean_nearest(sites)

    def valid_states(self):
        for combo in itertools.combinations(range(self.num_qubits), self.problem.k):
            yield sum(1 << i for i in combo), list(combo)

    def xy_pairs(self):
        return ring_pairs(range(self.num_qubits))

    def initial_statevector(self):
        return dicke_vector(self.num_qubits, self.problem.k)

    def initial_circuit(self):
        return dicke_state(self.num_qubits, self.problem.k)

    def describe(self):
        d = super().describe()
        d.update({"valid_solutions": math.comb(self.num_qubits, self.problem.k),
                  "cost_model": self.cost,
                  "gate_scaling": "polynomial (Z/ZZ terms)" if self.cost == "pairwise"
                  else "exponential (Walsh expansion of the coverage table)"})
        return d


def encode(problem, encoding: str = "auto", **options) -> Encoding:
    """Pick an encoding for ``problem``."""
    if isinstance(problem, PlacementProblem):
        return Placement(problem, **options)
    if encoding in ("auto", "compact"):
        return CompactRouting(problem, **options)
    if encoding == "onehot":
        return OneHotRouting(problem, **options)
    raise ValueError(f"unknown encoding {encoding!r}")
