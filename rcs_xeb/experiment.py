"""Orquesta el experimento RCS+XEB completo: generar, ejecutar, puntuar.

Flujo recomendado en ARCHITECTURE.md: validar en AerSimulator primero,
enviar en modo batch vía Sampler para la corrida real.
"""

from __future__ import annotations

from dataclasses import dataclass

from qiskit.circuit import QuantumCircuit
from qiskit.providers import BackendV2
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import SamplerV2

from .circuits import generate_rcs_batch
from .xeb import ideal_probabilities, xeb_fidelity


@dataclass
class CircuitScore:
    circuit: QuantumCircuit
    counts: dict[str, int]
    xeb_score: float


def run_experiment(
    num_qubits: int,
    depth: int,
    num_instances: int,
    shots: int,
    backend: BackendV2,
    seed: int | None = None,
) -> list[CircuitScore]:
    """Genera `num_instances` circuitos RCS, los ejecuta en batch contra
    `backend` y calcula el XEB score de cada uno.

    `backend` es el único punto de acoplo con simulador/hardware real
    (D6) — se transpila para el backend dado y se envía con SamplerV2 en
    un único job batch (ver flujo recomendado en ARCHITECTURE.md).
    """
    circuits = generate_rcs_batch(num_qubits, depth, num_instances, seed=seed)

    pm = generate_preset_pass_manager(backend=backend, optimization_level=1)
    transpiled = [pm.run(qc) for qc in circuits]

    sampler = SamplerV2(mode=backend)
    job = sampler.run(transpiled, shots=shots)
    result = job.result()

    scores = []
    for original, pub_result in zip(circuits, result):
        counts = pub_result.data.c.get_counts()
        ideal_probs = ideal_probabilities(original)
        score = xeb_fidelity(counts, ideal_probs, num_qubits)
        scores.append(CircuitScore(circuit=original, counts=counts, xeb_score=score))

    return scores
