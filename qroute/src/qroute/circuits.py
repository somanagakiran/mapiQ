"""Circuit building blocks: Dicke states, XY mixers, diagonal Hamiltonians."""
from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

import numpy as np


# =============================================================== Dicke states
def dicke_state(n: int, k: int):
    """Deterministic |D^n_k> preparation (Bärtschi & Eidenbenz, FCT 2019).

    Uniform superposition of all n-qubit basis states with Hamming weight k,
    using O(n k) gates -- no exponential state-preparation synthesis.
    """
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import RYGate

    if not 0 <= k <= n:
        raise ValueError("need 0 <= k <= n")
    qc = QuantumCircuit(n, name=f"Dicke({n},{k})")
    if k == 0:
        return qc
    for q in range(n - k, n):
        qc.x(q)
    if k == n:
        return qc

    def scs(m: int, kk: int):
        # Split & cyclic shift on 1-indexed qubits m-kk .. m  (0-indexed: -1)
        a, b = m - 2, m - 1
        qc.cx(a, b)
        qc.cry(2 * math.acos(math.sqrt(1 / m)), b, a)
        qc.cx(a, b)
        for l in range(2, kk + 1):
            a, mid = m - l - 1, m - l
            qc.cx(a, b)
            qc.append(RYGate(2 * math.acos(math.sqrt(l / m))).control(2), [b, mid, a])
            qc.cx(a, b)

    for m in range(n, k, -1):
        scs(m, k)
    for m in range(k, 1, -1):
        scs(m, m - 1)
    return qc


def dicke_vector(n: int, k: int) -> np.ndarray:
    v = np.zeros(1 << n, dtype=complex)
    states = [s for s in range(1 << n) if bin(s).count("1") == k]
    v[states] = 1 / math.sqrt(len(states))
    return v


# =============================================================== mixers
def ring_pairs(qubits: Sequence[int]) -> list:
    """Nearest-neighbour ring over ``qubits`` (a line for 2 qubits)."""
    q = list(qubits)
    if len(q) < 2:
        return []
    pairs = [(q[i], q[i + 1]) for i in range(len(q) - 1)]
    if len(q) > 2:
        pairs.append((q[-1], q[0]))
    return pairs


def apply_xy_mixer(qc, pairs: Iterable, beta):
    """exp(-i beta (XX+YY)/2) on each pair: preserves Hamming weight."""
    from qiskit.circuit.library import XXPlusYYGate
    for a, b in pairs:
        qc.append(XXPlusYYGate(2 * beta), [a, b])


# =============================================================== Hamiltonians
def walsh_coefficients(diagonal: np.ndarray) -> np.ndarray:
    """Fast Walsh-Hadamard transform: f(s) = sum_S c_S prod_{q in S} z_q(s),
    with z_q = +1 for bit 0 and -1 for bit 1 (the Z eigenvalue)."""
    c = np.asarray(diagonal, dtype=float).copy()
    n = int(round(math.log2(len(c))))
    if 1 << n != len(c):
        raise ValueError("diagonal length must be a power of two")
    h = 1
    while h < len(c):
        c = c.reshape(-1, 2, h)
        a, b = c[:, 0, :].copy(), c[:, 1, :].copy()
        c[:, 0, :], c[:, 1, :] = a + b, a - b
        c = c.reshape(-1)
        h *= 2
    return c / len(c)


def diagonal_to_pauli(diagonal: np.ndarray, max_terms: Optional[int] = None,
                      rel_tol: float = 1e-10):
    """Exact (or truncated) Z-basis Pauli expansion of a diagonal operator.

    Returns ``(SparsePauliOp, kept_fraction)`` where the constant term is
    dropped (global phase) and ``kept_fraction`` is the share of the
    non-constant spectral weight (sum of c_S^2) that survives truncation.
    """
    from qiskit.quantum_info import SparsePauliOp

    c = walsh_coefficients(diagonal)
    n = int(round(math.log2(len(c))))
    idx = np.arange(1, len(c))
    mags = np.abs(c[1:])
    total = float((c[1:] ** 2).sum()) or 1.0
    keep = idx[mags > rel_tol * (mags.max() if len(mags) else 1.0)]
    if max_terms is not None and len(keep) > max_terms:
        keep = keep[np.argsort(-np.abs(c[keep]))[:max_terms]]
    terms = [("Z" * bin(S).count("1"), [q for q in range(n) if (S >> q) & 1], float(c[S]))
             for S in sorted(keep)]
    if not terms:
        terms = [("Z", [0], 0.0)]
    op = SparsePauliOp.from_sparse_list(terms, num_qubits=n)
    return op, float((c[keep] ** 2).sum() / total)


def quadratic_to_pauli(n: int, linear: np.ndarray, quadratic: dict):
    """Ising form of  sum_a h_a x_a + sum_{a<b} J_ab x_a x_b  (x = (1-Z)/2),
    constant dropped."""
    from qiskit.quantum_info import SparsePauliOp
    terms = []
    for q, h in enumerate(linear):
        if abs(h) > 1e-14:
            terms.append(("Z", [q], -h / 2))
    for (a, b), J in quadratic.items():
        if abs(J) > 1e-14:
            terms += [("Z", [a], -J / 4), ("Z", [b], -J / 4), ("ZZ", [a, b], J / 4)]
    if not terms:
        terms = [("Z", [0], 0.0)]
    return SparsePauliOp.from_sparse_list(terms, num_qubits=n).simplify()


def pauli_diagonal(op) -> np.ndarray:
    """Diagonal of a Z-only SparsePauliOp over all basis states."""
    n = op.num_qubits
    states = np.arange(1 << n, dtype=np.int64)
    diag = np.zeros(1 << n)
    for label, coeff in zip(op.paulis.to_labels(), op.coeffs):
        if set(label) - {"Z", "I"}:
            raise ValueError("operator is not diagonal")
        sign = np.ones(1 << n)
        for q, ch in enumerate(reversed(label)):
            if ch == "Z":
                sign *= 1 - 2 * ((states >> q) & 1)
        diag += float(np.real(coeff)) * sign
    return diag
