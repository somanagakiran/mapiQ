"""Execution targets for QAOA circuits, all driven through SamplerV2.

* ``aer``   - ideal (noise-free) Qiskit Aer simulation.
* ``noisy`` - Aer with the calibrated noise model + coupling map of a real IBM
              device (qiskit-ibm-runtime fake backends, no account needed).
* ``ibm``   - a real IBM Quantum processor via Qiskit Runtime.  Credentials
              come from env vars ``QISKIT_IBM_TOKEN`` / ``QISKIT_IBM_INSTANCE``
              or an account saved with ``QiskitRuntimeService.save_account``.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Optional

log = logging.getLogger(__name__)

SIM_BASIS = ["rz", "sx", "x", "cx"]
DEFAULT_FAKE = os.environ.get("QMP_FAKE_BACKEND", "FakeTorino")
NOISY_MAX_QUBITS = int(os.environ.get("QMP_NOISY_MAX_QUBITS", "12"))


def _int_counts(pub_result) -> dict:
    # build_circuit() uses measure_all(), which names the register "meas".
    return {int(k): int(v) for k, v in pub_result.data.meas.get_int_counts().items()}


class Device:
    kind = "base"
    name = "base"

    def compile(self, circuit):
        raise NotImplementedError

    def run(self, isa_circuit, shots: int, num_qubits: int) -> dict:
        raise NotImplementedError

    def describe(self) -> dict:
        return {"kind": self.kind, "name": self.name}


class AerIdealDevice(Device):
    kind = "aer"
    name = "aer_simulator (ideal)"

    def __init__(self, seed: Optional[int] = 1234):
        from qiskit.transpiler import generate_preset_pass_manager
        self.seed = seed
        self.pm = generate_preset_pass_manager(optimization_level=2, basis_gates=SIM_BASIS)

    def compile(self, circuit):
        return self.pm.run(circuit)

    def run(self, isa_circuit, shots, num_qubits):
        from qiskit_aer.primitives import SamplerV2
        sampler = SamplerV2(seed=self.seed)
        res = sampler.run([isa_circuit], shots=shots).result()
        return {"counts": _int_counts(res[0]), "device": {**self.describe(), "shots": shots}}


@lru_cache(maxsize=4)
def _fake_backend(name: str):
    from qiskit_ibm_runtime import fake_provider
    cls = getattr(fake_provider, name, None)
    if cls is None:
        raise ValueError(f"unknown fake backend {name!r}")
    return cls()


def list_fake_backends() -> list:
    try:
        from qiskit_ibm_runtime import fake_provider
    except ImportError:
        return []
    preferred = ["FakeTorino", "FakeFez", "FakeMarrakesh", "FakeSherbrooke", "FakeBrisbane",
                 "FakeKyiv", "FakeOsaka", "FakeNairobi", "FakeManilaV2"]
    return [n for n in preferred if hasattr(fake_provider, n)]


class NoisyFakeDevice(Device):
    kind = "noisy"

    def __init__(self, backend_name: str = DEFAULT_FAKE):
        from qiskit.transpiler import generate_preset_pass_manager
        self.backend = _fake_backend(backend_name)
        self.name = f"{self.backend.name} (noise model)"
        self.pm = generate_preset_pass_manager(optimization_level=3, backend=self.backend,
                                               seed_transpiler=11)

    def compile(self, circuit):
        return self.pm.run(circuit)

    def run(self, isa_circuit, shots, num_qubits):
        if num_qubits > NOISY_MAX_QUBITS:
            raise ValueError(f"noisy simulation limited to {NOISY_MAX_QUBITS} qubits "
                             f"(problem needs {num_qubits}); use fewer stops or the hybrid solver")
        from qiskit_aer import AerSimulator
        from qiskit_aer.primitives import SamplerV2
        sim = AerSimulator.from_backend(self.backend)
        sampler = SamplerV2(seed=99, options={"backend_options": {
            "noise_model": sim.options.noise_model,
            "method": "automatic",
        }})
        res = sampler.run([isa_circuit], shots=shots).result()
        return {"counts": _int_counts(res[0]),
                "device": {**self.describe(), "shots": shots,
                           "processor_qubits": self.backend.num_qubits,
                           "basis_gates": sorted(self.backend.operation_names)}}


def ibm_configured() -> bool:
    if os.environ.get("QISKIT_IBM_TOKEN"):
        return True
    try:
        from qiskit_ibm_runtime import QiskitRuntimeService
        return bool(QiskitRuntimeService.saved_accounts())
    except Exception:
        return False


class IBMQuantumDevice(Device):
    kind = "ibm"

    def __init__(self, backend_name: Optional[str] = None, min_qubits: int = 1):
        from qiskit_ibm_runtime import QiskitRuntimeService
        from qiskit.transpiler import generate_preset_pass_manager
        token = os.environ.get("QISKIT_IBM_TOKEN")
        instance = os.environ.get("QISKIT_IBM_INSTANCE")
        if token:
            self.service = QiskitRuntimeService(channel="ibm_quantum_platform",
                                                token=token, instance=instance)
        else:
            self.service = QiskitRuntimeService()
        if backend_name:
            self.backend = self.service.backend(backend_name)
        else:
            self.backend = self.service.least_busy(operational=True, simulator=False,
                                                   min_num_qubits=min_qubits)
        self.name = self.backend.name
        self.pm = generate_preset_pass_manager(optimization_level=3, backend=self.backend)
        self.on_submit = None  # optional callback(job_id)

    def compile(self, circuit):
        return self.pm.run(circuit)

    def run(self, isa_circuit, shots, num_qubits):
        from qiskit_ibm_runtime import SamplerV2
        sampler = SamplerV2(mode=self.backend)
        # Error suppression that's cheap and safe on Heron/Eagle devices.
        try:
            sampler.options.dynamical_decoupling.enable = True
            sampler.options.dynamical_decoupling.sequence_type = "XpXm"
            sampler.options.twirling.enable_gates = True
        except Exception:
            pass
        job = sampler.run([isa_circuit], shots=shots)
        job_id = job.job_id()
        log.info("Submitted IBM Quantum job %s on %s", job_id, self.name)
        if self.on_submit:
            self.on_submit(job_id)
        res = job.result()
        return {"counts": _int_counts(res[0]),
                "device": {**self.describe(), "shots": shots, "job_id": job_id,
                           "processor_qubits": self.backend.num_qubits}}


def get_device(kind: str, backend_name: Optional[str] = None, min_qubits: int = 1) -> Device:
    if kind == "aer":
        return AerIdealDevice()
    if kind == "noisy":
        return NoisyFakeDevice(backend_name or DEFAULT_FAKE)
    if kind == "ibm":
        if not ibm_configured():
            raise ValueError("IBM Quantum is not configured: set QISKIT_IBM_TOKEN "
                             "(and optionally QISKIT_IBM_INSTANCE) before starting the server")
        return IBMQuantumDevice(backend_name, min_qubits)
    raise ValueError(f"unknown device {kind!r} (use aer | noisy | ibm)")
