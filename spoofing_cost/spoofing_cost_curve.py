"""Curva de coste de falsificación: ¿a partir de qué tamaño de circuito deja
de poder falsificarse el muestreo dentro de la ventana de tiempo que
tendría el operador?

Un falsificador no ejecuta nada en un ordenador cuántico: simula el
circuito en un ordenador clásico y muestrea de la distribución ideal (sus
muestras dan un XEB incluso mejor que el hardware real). Solo puede
detectarse si eso no le da tiempo: si tarda más que la latencia de un job
honesto, que es la ventana que tendría en un protocolo de reto-respuesta.

Mide, en esta máquina:
1. Tiempo de falsificar 2000 muestras con los dos métodos clásicos
   relevantes:
   - vector de estado (coste exponencial en el número de qubits),
   - matrix product states, MPS (coste exponencial en el entrelazamiento:
     para una cadena 1D con profundidad fija crece de forma polinómica
     con los qubits; para una rejilla 2D, exponencial con el lado).
   Para dos topologías de circuito: la cadena 1D que usa hoy el proyecto
   (`rcs_xeb/circuits.py`) y una rejilla 2D con el mismo tipo de capas.
2. Barrido de profundidad para la cadena 1D con MPS (su coste crece con la
   profundidad, no con los qubits).
3. XEB esperado en hardware Heron real para cada tamaño, con el modelo de
   fidelidad digital (producto de las fidelidades de cada puerta y
   medida del circuito transpilado), usando la calibración que trae
   `FakeMarrakesh` sin conexión. Se contrasta con lo medido en hardware.
4. La ventana: latencia real de los jobs honestos de `seed_pool/generation_log.json`.

Todo corre sin hardware ni cuenta de IBM (D6).

Limitaciones a decir siempre que se citen estos números:
- Es un portátil (16 hilos, 15 GB). Un adversario con un clúster o GPUs
  falsifica órdenes de magnitud más rápido: los tamaños "seguros" que
  salen aquí son una cota optimista para el defensor, no una garantía.
- Solo se prueban dos métodos clásicos. Existen otros (redes de tensores
  generales, métodos que explotan el ruido del propio hardware) que
  pueden ser más rápidos.
- El modelo de fidelidad es una estimación estándar (Arute et al. 2019),
  no una medición; la calibración publicada puede estar desfasada (D22).

Ejecutar: ./.venv/bin/python3 spoofing_cost/spoofing_cost_curve.py
"""

from __future__ import annotations

import json
import multiprocessing as mp
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from qiskit import QuantumCircuit  # noqa: E402

from rcs_xeb.circuits import generate_rcs_circuit  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent
DEPTH = 16  # la profundidad que usa hoy la reserva de semillas
SHOTS = 2000
TIMEOUT_S = 240.0  # por medición; más allá, "no cabe en este portátil"
MAX_SV_QUBITS = 28  # 2^28 amplitudes = 4,3 GB; 29 ya no cabe en 15 GB
XEB_CHECK_MAX_QUBITS = 20  # comprobar el XEB de las muestras falsas hasta aquí
SEED = 7

SERIES = {
    # (topología, método): tamaños. En 1D el tamaño es el nº de qubits;
    # en 2D, el lado L de una rejilla L x L.
    ("1d", "statevector"): [8, 12, 16, 20, 24, 26, 28],
    ("1d", "matrix_product_state"): [8, 16, 32, 64, 128, 156],
    ("2d", "statevector"): [3, 4, 5],
    ("2d", "matrix_product_state"): [3, 4, 5, 6, 7, 8],
}
DEPTH_SWEEP = {"topology": "1d", "qubits": 32, "depths": [16, 24, 32, 40, 48]}
MODEL_SIZES = {"1d": [8, 12, 16, 24, 32, 48, 64, 96, 128], "2d": [3, 4, 5, 6, 7, 8]}
MEASURED_ON_HARDWARE = [  # hardware_comparison/output_*/metadata.json
    {"qubits": 8, "depth": 16, "xeb": 0.9276, "backend": "ibm_marrakesh"},
    {"qubits": 12, "depth": 20, "xeb": 0.5738, "backend": "ibm_marrakesh"},
]


def grid_circuit(rows: int, cols: int, depth: int, seed: int) -> QuantumCircuit:
    """Mismo tipo de capas que `generate_rcs_circuit` (rotación de un qubit
    con eje y ángulo aleatorios + CNOTs), pero sobre una rejilla 2D,
    rotando cuatro patrones de acoplamiento (horizontal par/impar,
    vertical par/impar) como en los experimentos de RCS en 2D."""
    rng = np.random.default_rng(seed)
    n = rows * cols
    qc = QuantumCircuit(n, n)

    def idx(r, c):
        return r * cols + c

    for layer in range(depth):
        for q in range(n):
            getattr(qc, rng.choice(("rx", "ry", "rz")))(float(rng.uniform(0, 2 * np.pi)), q)
        pattern = layer % 4
        if pattern < 2:  # horizontal
            for r in range(rows):
                for c in range(pattern, cols - 1, 2):
                    qc.cx(idx(r, c), idx(r, c + 1))
        else:  # vertical
            for c in range(cols):
                for r in range(pattern - 2, rows - 1, 2):
                    qc.cx(idx(r, c), idx(r + 1, c))
    qc.measure(range(n), range(n))
    return qc


def build(topology: str, size: int, depth: int) -> QuantumCircuit:
    if topology == "1d":
        return generate_rcs_circuit(size, depth, seed=SEED)
    return grid_circuit(size, size, depth, seed=SEED)


def _spoof_worker(queue, topology: str, size: int, method: str, depth: int) -> None:
    from qiskit_aer import AerSimulator

    from rcs_xeb.xeb import ideal_probabilities, xeb_fidelity

    qc = build(topology, size, depth)
    sim = AerSimulator(method=method)
    t0 = time.perf_counter()
    result = sim.run(qc, shots=SHOTS, seed_simulator=SEED).result()
    elapsed = time.perf_counter() - t0
    if not result.success:
        queue.put({"status": "failed", "detail": str(result.status)})
        return
    out = {"status": "ok", "seconds": elapsed, "qubits": qc.num_qubits}
    if qc.num_qubits <= XEB_CHECK_MAX_QUBITS:
        counts = result.get_counts()
        out["spoofed_xeb"] = xeb_fidelity(counts, ideal_probabilities(qc), qc.num_qubits)
    queue.put(out)


def measure(topology: str, size: int, method: str, depth: int = DEPTH) -> dict:
    """Una medición en un proceso aparte, con tiempo límite: un tamaño que
    no cabe en memoria o tarda demasiado no tumba el resto."""
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    proc = ctx.Process(target=_spoof_worker, args=(queue, topology, size, method, depth))
    proc.start()
    proc.join(TIMEOUT_S)
    base = {"topology": topology, "size": size, "method": method, "depth": depth}
    if proc.is_alive():
        proc.kill()
        proc.join()
        return {**base, "status": "timeout", "detail": f"> {TIMEOUT_S:.0f} s"}
    if not queue.empty():
        return {**base, **queue.get()}
    return {**base, "status": "failed", "detail": f"el proceso terminó con código {proc.exitcode} (¿memoria?)"}


def qubits_of(topology: str, size: int) -> int:
    return size if topology == "1d" else size * size


def predicted_hardware_xeb(topology: str, size: int, depth: int = DEPTH) -> dict:
    """Modelo de fidelidad digital: producto de (1 - error) de cada puerta y
    medida del circuito transpilado a Heron, con la calibración de
    FakeMarrakesh. En una rejilla 2D el transpilador añade SWAPs (Heron es
    heavy-hex, grado máximo 3), que también cuentan.

    La calibración guardada marca algunos acopladores como defectuosos
    (error = 1). Una ejecución real los evitaría, así que se sustituyen
    por la mediana de su tipo de operación y se cuenta cuántos aparecen."""
    from qiskit import transpile
    from qiskit_ibm_runtime.fake_provider import FakeMarrakesh

    import statistics

    backend = FakeMarrakesh()
    medians = {
        name: statistics.median(
            p.error for p in backend.target[name].values()
            if p is not None and p.error is not None and p.error < 0.5
        )
        for name in ("cz", "sx", "x", "measure")
    }
    qc = build(topology, size, depth)
    tq = transpile(qc, backend, optimization_level=1, seed_transpiler=SEED)
    fidelity, two_q, defective = 1.0, 0, 0
    for inst in tq.data:
        name = inst.operation.name
        if name in ("barrier", "delay"):
            continue
        qargs = tuple(tq.find_bit(q).index for q in inst.qubits)
        props = backend.target[name].get(qargs) if name in backend.target else None
        err = props.error if props is not None and props.error is not None else 0.0
        if err >= 0.5:
            defective += 1
            err = medians.get(name, 0.0)
        fidelity *= 1.0 - err
        two_q += len(qargs) == 2
    return {
        "topology": topology, "size": size, "qubits": qc.num_qubits, "depth": depth,
        "two_qubit_gates_after_transpile": two_q, "predicted_xeb": fidelity,
        "defective_ops_replaced_by_median": defective,
    }


def predicted_native_grid_xeb(size: int, depth: int = DEPTH) -> dict:
    """Estimación para un chip con acoplamiento nativo en rejilla cuadrada
    (sin SWAP), con las tasas de error MEDIANAS de FakeMarrakesh: cada CNOT
    cuenta como una CZ más puertas de un qubit, cada rotación como dos sx,
    y una medida por qubit. Es una estimación de qué cambiaría la
    conectividad, no la calibración de ningún chip real."""
    import statistics

    from qiskit_ibm_runtime.fake_provider import FakeMarrakesh

    t = FakeMarrakesh().target
    med = {
        name: statistics.median(
            p.error for p in t[name].values() if p is not None and p.error is not None and p.error < 0.5
        )
        for name in ("cz", "sx", "measure")
    }
    qc = build("2d", size, depth)
    cx = sum(1 for i in qc.data if i.operation.name == "cx")
    rot = sum(1 for i in qc.data if i.operation.name in ("rx", "ry", "rz"))
    fidelity = ((1 - med["cz"]) ** cx * (1 - med["sx"]) ** (2 * rot + 2 * cx)
                * (1 - med["measure"]) ** qc.num_qubits)
    return {"topology": "2d_native", "size": size, "qubits": qc.num_qubits, "depth": depth,
            "two_qubit_gates_after_transpile": cx, "predicted_xeb": fidelity,
            "defective_ops_replaced_by_median": 0}


def honest_latency() -> dict:
    log = json.loads((ROOT / "seed_pool" / "generation_log.json").read_text())
    lat = sorted(
        (datetime.fromisoformat(e["t_result"]) - datetime.fromisoformat(e["t_commit"])).total_seconds()
        for e in log
        if e.get("t_result") and e.get("t_commit") and str(e.get("backend_name", "")).startswith("ibm_")
    )
    return {
        "jobs": len(lat), "min_s": lat[0], "p10_s": lat[len(lat) // 10],
        "median_s": statistics.median(lat), "max_s": lat[-1],
    }


def model_only() -> None:
    """Recalcula solo el modelo de hardware sobre un results.json existente."""
    path = OUT_DIR / "results.json"
    results = json.loads(path.read_text())
    results["hardware_model"] = [
        predicted_hardware_xeb(t, s) for t, sizes in MODEL_SIZES.items() for s in sizes
    ] + [predicted_native_grid_xeb(s) for s in MODEL_SIZES["2d"]]
    for m in results["hardware_model"]:
        print(f"  {m['topology']} {m['qubits']:4d} qubits: XEB≈{m['predicted_xeb']:.3f} "
              f"({m['two_qubit_gates_after_transpile']} puertas de 2 qubits, "
              f"{m['defective_ops_replaced_by_median']} defectuosas sustituidas)")
    for ref in results["measured_on_hardware"]:
        ref["model_predicted_xeb"] = predicted_hardware_xeb("1d", ref["qubits"], ref["depth"])["predicted_xeb"]
    path.write_text(json.dumps(results, indent=2, ensure_ascii=False))


def main() -> None:
    if "--model-only" in sys.argv:
        model_only()
        return
    results: dict = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "machine": "portátil: 16 hilos, 15 GB RAM, AerSimulator en CPU",
        "shots": SHOTS, "depth": DEPTH, "timeout_s": TIMEOUT_S,
        "window": honest_latency(),
        "spoofing": [], "depth_sweep": [], "hardware_model": [],
        "measured_on_hardware": MEASURED_ON_HARDWARE,
    }
    print(f"Ventana (latencia de un job honesto en IBM): {results['window']}\n")

    for (topology, method), sizes in SERIES.items():
        for size in sizes:
            if method == "statevector" and qubits_of(topology, size) > MAX_SV_QUBITS:
                break
            r = measure(topology, size, method)
            results["spoofing"].append(r)
            print(f"  {topology} {method:22s} {qubits_of(topology, size):4d} qubits: "
                  f"{r['status']} {r.get('seconds', r.get('detail', '')):.2f}"
                  if r["status"] == "ok" else
                  f"  {topology} {method:22s} {qubits_of(topology, size):4d} qubits: {r['status']} {r['detail']}")
            if r["status"] != "ok":
                break  # tamaños mayores tampoco caben

    print("\nBarrido de profundidad (1D, MPS):")
    for depth in DEPTH_SWEEP["depths"]:
        r = measure("1d", DEPTH_SWEEP["qubits"], "matrix_product_state", depth)
        results["depth_sweep"].append(r)
        print(f"  {DEPTH_SWEEP['qubits']} qubits, profundidad {depth}: {r['status']} "
              f"{r.get('seconds', r.get('detail', ''))}")
        if r["status"] != "ok":
            break

    print("\nXEB esperado en Heron (modelo de calibración de FakeMarrakesh):")
    for topology, sizes in MODEL_SIZES.items():
        for size in sizes:
            m = predicted_hardware_xeb(topology, size)
            results["hardware_model"].append(m)
            print(f"  {topology} {m['qubits']:4d} qubits: XEB≈{m['predicted_xeb']:.3f} "
                  f"({m['two_qubit_gates_after_transpile']} puertas de 2 qubits)")
    for size in MODEL_SIZES["2d"]:
        results["hardware_model"].append(predicted_native_grid_xeb(size))
    for ref in MEASURED_ON_HARDWARE:
        m = predicted_hardware_xeb("1d", ref["qubits"], ref["depth"])
        ref["model_predicted_xeb"] = m["predicted_xeb"]
        print(f"  contraste: {ref['qubits']}q prof. {ref['depth']}: modelo {m['predicted_xeb']:.3f}, "
              f"medido {ref['xeb']:.3f}")

    (OUT_DIR / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\nResultados en {OUT_DIR / 'results.json'}")


if __name__ == "__main__":
    main()
