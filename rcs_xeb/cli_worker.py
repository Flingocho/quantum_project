"""Worker de línea de comandos: hace todo el trabajo de Qiskit en un
proceso Python fresco e independiente.

Motivo (ver `../modules/rcs_xeb.md`): Streamlit ejecuta la interfaz en un
hilo secundario, y el núcleo en Rust de Qiskit (`CircuitData`, usado por
`QuantumCircuit.__init__`) puede crashear con segmentation fault si se
inicializa por primera vez fuera del hilo principal del intérprete. La
única forma de garantizar que eso nunca ocurra es no ejecutar NINGÚN
código de Qiskit en el proceso/hilo de Streamlit: este script se invoca
como subproceso aparte (`python -m rcs_xeb.cli_worker`), hace todo el
trabajo (generar circuito, ejecutar, calcular XEB, dibujar el diagrama) y
devuelve solo datos planos (JSON) por stdout — nunca un objeto de Qiskit.

Protocolo: JSON por stdin, JSON por stdout, una sola línea.

    {"mode": "experiment", "num_qubits": 8, "depth": 16, "shots": 4000,
     "seed_source": "manual", "seed": 42}
    ->
    {"counts": {...}, "xeb_score": 1.02, "num_gates": 136,
     "circuit_png_b64": "...", "seed_used": 42, "seed_source": "manual"}

    {"mode": "experiment", "num_qubits": 8, "depth": 16, "shots": 4000,
     "seed_source": "public"}
    ->
    {..., "seed_used": 2385931042, "seed_source": "public",
     "public_block_height": 967113, "public_block_hash": "0000...961"}

    {"mode": "sweep", "num_qubits": 8, "depths": [4, 8, 12], "shots": 4000,
     "seed": 42}
    ->
    {"depths": [4, 8, 12], "scores": [3.1, 1.7, 1.1]}

    {"mode": "bloch", "steps": [{"axis": "rx", "angle": 1.57}, ...]}
    ->
    {"bloch_png_b64": "...", "amplitude_0": "0.707+0.000j",
     "amplitude_1": "0.000-0.707j", "prob_0": 0.5, "prob_1": 0.5}
"""

from __future__ import annotations

import base64
import io
import json
import sys


def _run_experiment_payload(params: dict) -> dict:
    import matplotlib

    matplotlib.use("Agg")

    from qiskit_aer import AerSimulator

    from .experiment import run_experiment

    seed_source = params.get("seed_source", "manual")
    extra: dict = {"seed_source": seed_source}

    if seed_source == "public":
        from .public_seed import get_public_seed

        public_seed = get_public_seed()
        seed = public_seed.seed
        extra["public_block_height"] = public_seed.block_height
        extra["public_block_hash"] = public_seed.block_hash
    else:
        seed = params.get("seed")

    backend = AerSimulator()
    [result] = run_experiment(
        num_qubits=params["num_qubits"],
        depth=params["depth"],
        num_instances=1,
        shots=params["shots"],
        backend=backend,
        seed=seed,
    )

    fig = result.circuit.draw(output="mpl", style="iqp", fold=-1)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")

    return {
        "counts": result.counts,
        "xeb_score": result.xeb_score,
        "num_gates": len(result.circuit.data),
        "circuit_png_b64": base64.b64encode(buf.getvalue()).decode("ascii"),
        "seed_used": seed,
        **extra,
    }


def _run_sweep_payload(params: dict) -> dict:
    from qiskit_aer import AerSimulator

    from .experiment import run_experiment

    backend = AerSimulator()
    scores = []
    for depth in params["depths"]:
        [result] = run_experiment(
            num_qubits=params["num_qubits"],
            depth=depth,
            num_instances=1,
            shots=params["shots"],
            backend=backend,
            seed=params.get("seed"),
        )
        scores.append(result.xeb_score)

    return {"depths": params["depths"], "scores": scores}


def _run_bloch_payload(params: dict) -> dict:
    import matplotlib

    matplotlib.use("Agg")

    from qiskit.circuit import QuantumCircuit
    from qiskit.quantum_info import Statevector
    from qiskit.visualization import plot_bloch_multivector

    qc = QuantumCircuit(1)
    for step in params["steps"]:
        axis = step["axis"]
        if axis not in ("rx", "ry", "rz"):
            raise ValueError(f"eje desconocido: {axis!r}")
        getattr(qc, axis)(step["angle"], 0)

    sv = Statevector.from_instruction(qc)
    amp0, amp1 = sv.data

    fig = plot_bloch_multivector(sv, title="Estado del qubit", figsize=(3.2, 3.2))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")

    return {
        "bloch_png_b64": base64.b64encode(buf.getvalue()).decode("ascii"),
        "amplitude_0": f"{amp0.real:+.3f}{amp0.imag:+.3f}j",
        "amplitude_1": f"{amp1.real:+.3f}{amp1.imag:+.3f}j",
        "prob_0": abs(amp0) ** 2,
        "prob_1": abs(amp1) ** 2,
    }


def main() -> None:
    params = json.loads(sys.stdin.read())
    mode = params.get("mode")
    try:
        if mode == "experiment":
            payload = _run_experiment_payload(params)
        elif mode == "sweep":
            payload = _run_sweep_payload(params)
        elif mode == "bloch":
            payload = _run_bloch_payload(params)
        else:
            raise ValueError(f"mode desconocido: {mode!r}")
    except Exception as exc:  # noqa: BLE001 - se reporta al proceso padre
        payload = {"error": f"{type(exc).__name__}: {exc}"}

    sys.stdout.write(json.dumps(payload))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
