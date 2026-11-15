"""qroute -- QAOA for routing and facility placement on Qiskit 2.x.

Quick start::

    from qroute import RoutingProblem, QAOASolver
    problem = RoutingProblem.from_coordinates([(17.36, 78.47), (17.37, 78.48), ...])
    result = QAOASolver(reps=3).solve(problem)      # Aer SamplerV2 by default
    print(result.solution, result.amplification)

Any Qiskit ``SamplerV2`` works, including Qiskit Runtime on IBM hardware.
"""
from .classical import placement_baselines, routing_baselines
from .encodings import CompactRouting, OneHotRouting, Placement, encode
from .hybrid import QLNSResult, solve_qlns
from .problems import PlacementProblem, RoutingProblem, distance_matrix, haversine_km
from .solver import QAOAResult, QAOASolver

__version__ = "0.1.0"

__all__ = [
    "RoutingProblem", "PlacementProblem", "QAOASolver", "QAOAResult",
    "CompactRouting", "OneHotRouting", "Placement", "encode",
    "solve_qlns", "QLNSResult", "routing_baselines", "placement_baselines",
    "distance_matrix", "haversine_km", "__version__",
]
