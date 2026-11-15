"""IBM processor data for the chip view: topology, layout and calibration.

All values come from the backend's ``Target``: for the fake backends that is
the calibration snapshot shipped with qiskit-ibm-runtime; for a real device it
is IBM's latest calibration.
"""
from __future__ import annotations

from collections import defaultdict, deque
from functools import lru_cache

TWO_Q_GATES = ("cz", "ecr", "cx")


def heavy_hex_layout(num_qubits: int, edges) -> dict:
    """Grid coordinates for IBM heavy-hex style chips.

    IBM numbers each row of the lattice consecutively, so edges (i, i+1)
    form the rows; every other qubit is a "bridge" between two rows.  Rows are
    stacked vertically and shifted horizontally so that bridges sit between
    the two row qubits they connect.  Falls back to a simple grid otherwise.
    """
    adj = defaultdict(set)
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    # rows = maximal runs of consecutive indices joined by an edge
    rows, cur = [], [0]
    for q in range(1, num_qubits):
        if q - 1 in adj[q]:
            cur.append(q)
        else:
            rows.append(cur)
            cur = [q]
    rows.append(cur)
    long_rows = [r for r in rows if len(r) >= 4]
    row_of = {q: i for i, r in enumerate(long_rows) for q in r}
    if len(long_rows) < 2:
        cols = int(num_qubits ** 0.5) + 1
        return {q: (q % cols, q // cols) for q in range(num_qubits)}

    # horizontal offset of each row, solved from bridge constraints (BFS)
    offset = {0: 0}
    links = defaultdict(list)  # row -> (other row, delta)
    bridges = [q for q in range(num_qubits) if q not in row_of]
    for b in bridges:
        nbrs = [n for n in adj[b] if n in row_of]
        if len(nbrs) == 2:
            (a, c) = sorted(nbrs, key=lambda n: row_of[n])
            ra, rc = row_of[a], row_of[c]
            pa, pc = long_rows[ra].index(a), long_rows[rc].index(c)
            links[ra].append((rc, pa - pc))
            links[rc].append((ra, pc - pa))
    square = not bridges
    if square:   # e.g. square-lattice chips: rows are joined directly, not via bridge qubits
        for a in range(num_qubits):
            for b in adj[a]:
                if a in row_of and b in row_of and row_of[b] == row_of[a] + 1:
                    ra, rb = row_of[a], row_of[b]
                    links[ra].append((rb, long_rows[ra].index(a) - long_rows[rb].index(b)))
                    links[rb].append((ra, long_rows[rb].index(b) - long_rows[ra].index(a)))
    queue = deque([0])
    while queue:
        r = queue.popleft()
        for other, delta in links[r]:
            if other not in offset:
                offset[other] = offset[r] + delta
                queue.append(other)
    pos = {}
    for i, r in enumerate(long_rows):
        for j, q in enumerate(r):
            pos[q] = (offset.get(i, 0) + j, (1 if square else 2) * i)
    for b in bridges:
        nbrs = [n for n in adj[b] if n in pos]
        if nbrs:
            x = sum(pos[n][0] for n in nbrs) / len(nbrs)
            y = sum(pos[n][1] for n in nbrs) / len(nbrs)
            if len(nbrs) == 1:
                y += 1
            pos[b] = (x, y)
        else:
            pos[b] = (0, -2)
    minx = min(p[0] for p in pos.values())
    return {q: (x - minx, y) for q, (x, y) in pos.items()}


def _fake_backend(name: str):
    from qiskit_ibm_runtime import fake_provider
    cls = getattr(fake_provider, name, None)
    if cls is None or not name.startswith("Fake"):
        raise ValueError(f"unknown device model {name!r}")
    return cls()


# Real IBM processors whose topology and calibration ship with qiskit-ibm-runtime
# (newest calibrations first).  Runs on them are simulated with the chip's
# measured error rates; live runs need an IBM Quantum account (device "ibm").
CHIP_MODELS = ["FakePittsburgh", "FakeKingston", "FakeBoston", "FakeAachen", "FakeMiami", "FakeBerlin",
               "FakeStrasbourg", "FakeBrussels", "FakeNighthawk", "FakeTorino", "FakeFez", "FakeMarrakesh",
               "FakeSherbrooke", "FakeBrisbane", "FakeKyiv", "FakeQuebec", "FakeKawasaki", "FakeCusco"]


def public_name(name: str) -> str:
    """'fake_torino' / 'FakeTorino' -> 'ibm_torino' (the real processor's name)."""
    n = name[4:] if name.lower().startswith("fake") else name
    n = n.lstrip("_").replace("V2", "")
    return n if n.startswith("ibm_") else "ibm_" + n.lower()


def label(name: str) -> str:
    return "IBM " + public_name(name)[4:].replace("_", " ").title()


@lru_cache(maxsize=1)
def available_chips() -> list:
    try:
        from qiskit_ibm_runtime import fake_provider
    except ImportError:
        return []
    out = []
    for cls in CHIP_MODELS:
        if not hasattr(fake_provider, cls):
            continue
        b = fake_backend_cls(cls)
        props = b.properties()
        out.append({"id": public_name(cls), "label": label(cls), "qubits": b.num_qubits,
                    "calibrated": props.last_update_date.date().isoformat() if props else None, "cls": cls})
    return out


def model_class(chip_id: str):
    for c in available_chips():
        if c["id"] == chip_id or c["cls"] == chip_id:
            return c["cls"]
    return None


@lru_cache(maxsize=24)
def fake_backend_cls(cls: str):
    return _fake_backend(cls)


def fake_backend(chip_id: str):
    cls = model_class(chip_id)
    if cls is None:
        raise ValueError(f"unknown IBM processor {chip_id!r}")
    return fake_backend_cls(cls)


def chip_data(backend) -> dict:
    target = backend.target
    n = backend.num_qubits
    gate2 = next((g for g in TWO_Q_GATES if g in target.operation_names), None)
    edges, seen = [], set()
    if gate2:
        for (a, b), props in target[gate2].items():
            key = (min(a, b), max(a, b))
            if key in seen:
                continue
            seen.add(key)
            edges.append({"a": key[0], "b": key[1],
                          "error": getattr(props, "error", None) if props else None})
    pos = heavy_hex_layout(n, [(e["a"], e["b"]) for e in edges])
    qubits = []
    for q in range(n):
        qp = target.qubit_properties[q] if target.qubit_properties else None
        meas = target["measure"].get((q,)) if "measure" in target.operation_names else None
        x, y = pos.get(q, (0, 0))
        qubits.append({"id": q, "x": x, "y": y,
                       "t1_us": (qp.t1 * 1e6) if qp is not None and qp.t1 else None,
                       "t2_us": (qp.t2 * 1e6) if qp is not None and qp.t2 else None,
                       "readout_error": getattr(meas, "error", None) if meas else None})
    calibrated = None
    try:
        props = backend.properties()
        calibrated = props.last_update_date.isoformat() if props else None
    except Exception:
        pass
    errs = sorted(e["error"] for e in edges if e["error"] is not None)
    ro = sorted(q["readout_error"] for q in qubits if q["readout_error"] is not None)
    t1 = sorted(q["t1_us"] for q in qubits if q["t1_us"] is not None)
    med = lambda v: v[len(v) // 2] if v else None  # noqa: E731
    return {"name": public_name(backend.name), "label": label(backend.name), "num_qubits": n, "two_qubit_gate": gate2,
            "basis_gates": sorted(g for g in target.operation_names if g not in ("for_loop", "if_else", "switch_case", "while_loop")),
            "calibrated": calibrated, "qubits": qubits, "edges": edges,
            "median": {"two_qubit_error": med(errs), "readout_error": med(ro), "t1_us": med(t1)}}
