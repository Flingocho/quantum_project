"""Cálculo de cross-entropy benchmarking (XEB) fidelity.

Ver Bloque 1 de docs/ARCHITECTURE.md: XEB se usa como evidencia de calidad de
muestreo (no como certificación criptográfica completa, ver D4 en
docs/DECISIONS.md).
"""

from __future__ import annotations

from qiskit.circuit import QuantumCircuit
from qiskit.quantum_info import Statevector


def ideal_probabilities(circuit: QuantumCircuit) -> dict[str, float]:
    """Distribución de probabilidad ideal del circuito (sin ruido).

    Simula el circuito como vector de estado puro. Requiere quitar las
    puertas de medida: Statevector no admite operaciones clásicas.
    Factible hasta ~25-30 qubits (ver docs/ARCHITECTURE.md, límite del Bloque
    1).
    """
    unmeasured = circuit.remove_final_measurements(inplace=False)
    state = Statevector.from_instruction(unmeasured)
    num_qubits = circuit.num_qubits
    probs = state.probabilities()
    return {
        format(i, f"0{num_qubits}b"): float(p) for i, p in enumerate(probs)
    }


def xeb_fidelity(
    counts: dict[str, int],
    ideal_probs: dict[str, float],
    num_qubits: int,
) -> float:
    """Linear XEB fidelity a partir de bitstrings observados.

    F_XEB = 2^n * E[p_ideal(x)] - 1, promediado sobre los shots observados
    (Google Sycamore / estándar de la literatura de RCS). F_XEB cercano a
    1 indica que el muestreo real coincide con la distribución ideal;
    cercano a 0 indica ruido dominante / distribución uniforme.
    """
    total_shots = sum(counts.values())
    if total_shots == 0:
        raise ValueError("counts está vacío, no hay shots que evaluar")

    weighted_sum = sum(
        ideal_probs.get(bitstring, 0.0) * shots
        for bitstring, shots in counts.items()
    )
    mean_ideal_prob = weighted_sum / total_shots
    return (2**num_qubits) * mean_ideal_prob - 1
