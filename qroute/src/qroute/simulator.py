"""Vectorised statevector simulator specialised for QAOA.

The cost layer exp(-i*gamma*H_C) is diagonal, so it is one element-wise
phase multiply; mixers are batched single-qubit (RX) or two-qubit (XY)
rotations applied by reshaping the state tensor.  Agreement with
``qiskit.quantum_info.Statevector`` is unit-tested to ~1e-15.
"""
from __future__ import annotations

import math

import numpy as np

MAX_QUBITS = 22


class QAOASimulator:
    def __init__(self, encoding):
        n = encoding.num_qubits
        if n > MAX_QUBITS:
            raise ValueError(f"{n} qubits exceeds simulator limit of {MAX_QUBITS}")
        self.n = n
        self.E = np.asarray(encoding.train_diagonal, dtype=float)
        self.mixer = encoding.mixer
        self.pairs = encoding.xy_pairs()
        self.psi0 = encoding.initial_statevector().astype(complex)
        self.order = np.argsort(self.E, kind="stable")
        self.E_sorted = self.E[self.order]

    def _rx(self, psi, beta):
        c, s = math.cos(beta), -1j * math.sin(beta)
        for q in range(self.n):
            v = psi.reshape(-1, 2, 1 << q)
            a0 = v[:, 0, :].copy()
            a1 = v[:, 1, :]
            v[:, 0, :] = c * a0 + s * a1
            v[:, 1, :] = s * a0 + c * a1
        return psi

    def _xy(self, psi, beta):
        c, s = math.cos(beta), -1j * math.sin(beta)
        for a, b in self.pairs:
            lo, hi = min(a, b), max(a, b)
            v = psi.reshape(-1, 2, 1 << (hi - lo - 1), 2, 1 << lo)
            s01 = v[:, 0, :, 1, :].copy()
            s10 = v[:, 1, :, 0, :].copy()
            v[:, 0, :, 1, :] = c * s01 + s * s10
            v[:, 1, :, 0, :] = s * s01 + c * s10
        return psi

    def statevector(self, gammas, betas) -> np.ndarray:
        psi = self.psi0.copy()
        for g, b in zip(gammas, betas):
            psi *= np.exp(-1j * g * self.E)
            psi = self._rx(psi, b) if self.mixer == "x" else self._xy(psi, b)
        return psi

    def probabilities(self, gammas, betas) -> np.ndarray:
        p = np.abs(self.statevector(gammas, betas)) ** 2
        return p / p.sum()

    def expectation(self, probs) -> float:
        return float(probs @ self.E)

    def cvar(self, probs, alpha: float) -> float:
        """Mean energy of the lowest-energy ``alpha`` probability mass
        (Barkoutsos et al., Quantum 2020)."""
        ps = probs[self.order]
        cum = np.cumsum(ps)
        i = min(int(np.searchsorted(cum, alpha)), len(ps) - 1)
        before = cum[i - 1] if i > 0 else 0.0
        return (float(ps[:i] @ self.E_sorted[:i]) + (alpha - before) * self.E_sorted[i]) / alpha
