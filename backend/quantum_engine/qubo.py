"""QUBO / Ising encoding of the fixed-endpoint routing problem.

Binary variable ``x[i, p] = 1``  <=>  free node ``i`` is visited at position ``p``.
With ``k`` free nodes we need ``k*k`` qubits.  Fixing the start (and end) node
removes them from the encoding, which is what makes 6-stop paths (16 qubits)
tractable on today's simulators and small enough to try on IBM hardware.

Energy  E(x) = cost(x) + A * [ sum_i (1 - sum_p x_ip)^2 + sum_p (1 - sum_i x_ip)^2 ]

Qubit index ``q = i * k + p``.  Qiskit is little-endian, so qubit ``q`` is bit
``q`` of the integer that labels a basis state.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from scipy.optimize import linear_sum_assignment

from .problem import RoutingProblem


@dataclass
class RoutingQUBO:
    problem: RoutingProblem
    free: list
    k: int
    scale: float          # km per normalised distance unit
    penalty: float        # A, in normalised units
    constant: float
    linear: np.ndarray    # shape (n_qubits,)
    quadratic: dict       # {(a, b): J_ab} with a < b

    @property
    def num_qubits(self) -> int:
        return self.k * self.k

    def qubit(self, i: int, p: int) -> int:
        return i * self.k + p

    # ------------------------------------------------------------------ build
    @classmethod
    def build(cls, problem: RoutingProblem, penalty_factor: float = 2.0) -> "RoutingQUBO":
        free = problem.free_nodes
        k = len(free)
        if k == 0:
            raise ValueError("nothing to optimise: no free stops")
        nodes = [problem.start, problem.end, *free]
        sub = problem.distances[np.ix_(nodes, nodes)]
        scale = float(sub.max()) or 1.0
        D = problem.distances / scale
        s, e = problem.start, problem.end
        nq = k * k
        lin = np.zeros(nq)
        quad: dict = {}
        const = 0.0

        def q(i, p):
            return i * k + p

        def add_quad(a, b, v):
            if a == b:
                lin[a] += v
                return
            key = (a, b) if a < b else (b, a)
            quad[key] = quad.get(key, 0.0) + v

        # --- route length
        for i, fi in enumerate(free):
            lin[q(i, 0)] += D[s, fi]
            lin[q(i, k - 1)] += D[fi, e]
        for p in range(k - 1):
            for i, fi in enumerate(free):
                for j, fj in enumerate(free):
                    if i != j:
                        add_quad(q(i, p), q(j, p + 1), D[fi, fj])

        # --- one-hot penalties (rows: each node once; cols: each slot once)
        A = penalty_factor * 1.0  # distances are normalised to max 1
        groups = [[q(i, p) for p in range(k)] for i in range(k)] + \
                 [[q(i, p) for i in range(k)] for p in range(k)]
        for g in groups:
            const += A
            for a in g:
                lin[a] -= A
            for x in range(len(g)):
                for y in range(x + 1, len(g)):
                    add_quad(g[x], g[y], 2 * A)

        return cls(problem, free, k, scale, A, const, lin, quad)

    # ------------------------------------------------------------- energies
    def energy_vector(self) -> np.ndarray:
        """QUBO energy of every computational basis state (length 2**n)."""
        nq = self.num_qubits
        states = np.arange(1 << nq, dtype=np.int64)
        bits = ((states[:, None] >> np.arange(nq)) & 1).astype(np.float64)
        E = self.constant + bits @ self.linear
        for (a, b), v in self.quadratic.items():
            E += v * bits[:, a] * bits[:, b]
        return E

    def energy_of_bits(self, x: np.ndarray) -> float:
        E = self.constant + float(x @ self.linear)
        for (a, b), v in self.quadratic.items():
            E += v * x[a] * x[b]
        return E

    def to_sparse_pauli_op(self):
        """Ising Hamiltonian (diagonal, Z/ZZ terms) for Qiskit circuits.

        Uses x = (1 - Z)/2.  The constant offset is dropped (global phase).
        """
        from qiskit.quantum_info import SparsePauliOp

        terms = []
        for qb, h in enumerate(self.linear):
            if abs(h) > 1e-12:
                terms.append(("Z", [qb], -h / 2))
        for (a, b), J in self.quadratic.items():
            terms.append(("Z", [a], -J / 4))
            terms.append(("Z", [b], -J / 4))
            terms.append(("ZZ", [a, b], J / 4))
        return SparsePauliOp.from_sparse_list(terms, num_qubits=self.num_qubits).simplify()

    # ------------------------------------------------------------- decoding
    def bits_from_int(self, state: int) -> np.ndarray:
        return np.array([(state >> qb) & 1 for qb in range(self.num_qubits)], dtype=np.float64)

    def decode(self, state: int) -> Optional[list]:
        """Return the full route for a feasible basis state, else ``None``."""
        k = self.k
        x = self.bits_from_int(state).reshape(k, k)  # rows = nodes, cols = positions
        if not (np.all(x.sum(axis=0) == 1) and np.all(x.sum(axis=1) == 1)):
            return None
        order = [self.free[int(np.argmax(x[:, p]))] for p in range(k)]
        return self.problem.full_route(order)

    def encode(self, route) -> int:
        """Basis-state integer for a full route."""
        inner = list(route[1:-1])
        state = 0
        for p, node in enumerate(inner):
            i = self.free.index(node)
            state |= 1 << self.qubit(i, p)
        return state

    def marginal_decode(self, counts: dict) -> Optional[list]:
        """Robust decoding for noisy hardware.

        Builds P(x_ip = 1) from all shots and picks the permutation with the
        largest total marginal probability (Hungarian algorithm).  Always
        returns a valid route even if no single shot was feasible.
        """
        k = self.k
        total = sum(counts.values())
        if total == 0:
            return None
        M = np.zeros(self.num_qubits)
        for state, c in counts.items():
            M += self.bits_from_int(state) * c
        M = (M / total).reshape(k, k)
        rows, cols = linear_sum_assignment(-M)
        order = [None] * k
        for i, p in zip(rows, cols):
            order[p] = self.free[i]
        return self.problem.full_route(order)

    def feasible_states(self):
        """All (state, route) pairs that encode a valid permutation."""
        import itertools
        out = []
        for perm in itertools.permutations(self.free):
            r = self.problem.full_route(perm)
            out.append((self.encode(r), r))
        return out
