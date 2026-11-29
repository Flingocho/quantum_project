"""Worker de línea de comandos: hace todo el trabajo de Qiskit en un
proceso Python fresco e independiente.

Motivo (ver `docs/modules/rcs_xeb.md`): Streamlit ejecuta la interfaz en un
hilo secundario, y el núcleo en Rust de Qiskit (`CircuitData`, usado por
`QuantumCircuit.__init__`) puede crashear con segmentation fault si se
inicializa por primera vez fuera del hilo principal del intérprete. La
única forma de garantizar que eso nunca ocurra es no ejecutar NINGÚN
código de Qiskit en el proceso/hilo de Streamlit: este script se invoca
como subproceso aparte (`python -m rcs_xeb.cli_worker`), hace todo el
trabajo (generar circuito, ejecutar, calcular XEB, dibujar el diagrama) y
devuelve solo datos planos (JSON) por stdout — nunca un objeto de Qiskit.

Protocolo: JSON por stdin, JSON por stdout, una sola línea. El modo
"experiment" no dibuja el circuito (usar "circuit_image" aparte con el
seed_used devuelto) — así se puede cambiar el color del diagrama sin
repetir la simulación, que es la parte cara.

    {"mode": "experiment", "num_qubits": 8, "depth": 16, "shots": 4000,
     "seed_source": "manual", "seed": 42}
    ->
    {"counts": {...}, "xeb_score": 1.02, "num_gates": 136,
     "seed_used": 42, "seed_source": "manual"}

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

    {"mode": "circuit_image", "num_qubits": 8, "depth": 16, "seed": 42,
     "color_mode": "highlight_cnot"}
    ->
    {"circuit_png_b64": "..."}
"""

from __future__ import annotations

import base64
import io
import json
import sys

# Puertas de rotación de un qubit y de entrelazamiento que genera
# circuits.generate_rcs_circuit — usadas para construir los estilos de
# "resaltado" del diagrama (ver _build_circuit_style).
_ROTATION_GATE_NAMES = ("rx", "ry", "rz")
_ENTANGLING_GATE_NAMES = ("cx",)
_DIMMED_COLOR = ["#D9D9D9", "#999999"]  # [facecolor, fontcolor]


def _build_circuit_style(color_mode: str) -> str | dict:
    """Estilo para `QuantumCircuit.draw`. 'normal' usa el tema por
    defecto sin tocar nada; los otros dos apagan (gris) un grupo de
    puertas para que el otro grupo resalte — por ejemplo, apagar las
    rotaciones deja ver claramente el patrón de entrelazamiento en
    "ajedrez" que forman las CNOT.
    """
    if color_mode == "normal":
        return "iqp"
    if color_mode == "highlight_cnot":
        dimmed = _ROTATION_GATE_NAMES
    elif color_mode == "highlight_rotations":
        dimmed = _ENTANGLING_GATE_NAMES
    else:
        raise ValueError(f"color_mode desconocido: {color_mode!r}")
    return {"displaycolor": {gate: _DIMMED_COLOR for gate in dimmed}}


def _run_experiment_payload(params: dict) -> dict:
    # No dibuja el circuito: la interfaz pide la imagen por separado con
    # el modo "circuit_image" (así puede cambiar solo el color sin volver
    # a ejecutar el experimento completo).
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

    return {
        "counts": result.counts,
        "xeb_score": result.xeb_score,
        "num_gates": len(result.circuit.data),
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


def _run_circuit_image_payload(params: dict) -> dict:
    # Reconstruye el circuito (determinista, misma seed) sin volver a
    # ejecutarlo en el simulador — cambiar solo el color del diagrama no
    # necesita repetir la parte cara (simular + calcular XEB).
    import matplotlib

    matplotlib.use("Agg")

    from .circuits import generate_rcs_circuit

    qc = generate_rcs_circuit(
        num_qubits=params["num_qubits"], depth=params["depth"], seed=params.get("seed")
    )

    style = _build_circuit_style(params.get("color_mode", "normal"))
    fig = qc.draw(output="mpl", style=style, fold=-1)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")

    return {"circuit_png_b64": base64.b64encode(buf.getvalue()).decode("ascii")}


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
        elif mode == "circuit_image":
            payload = _run_circuit_image_payload(params)
        else:
            raise ValueError(f"mode desconocido: {mode!r}")
    except Exception as exc:  # noqa: BLE001 - se reporta al proceso padre
        payload = {"error": f"{type(exc).__name__}: {exc}"}

    sys.stdout.write(json.dumps(payload))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
