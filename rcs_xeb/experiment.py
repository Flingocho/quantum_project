"""Orquesta el experimento RCS+XEB completo: generar, ejecutar, puntuar.

Flujo recomendado en docs/ARCHITECTURE.md: validar en AerSimulator primero,
enviar en modo batch vía Sampler para la corrida real.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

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
    job_id: str | None = None
    submitted_at: str | None = None  # ISO-8601 UTC, capturado justo tras
    # el envío del job (antes de esperar el resultado) — evidencia de
    # que hubo una ejecución real contra ese backend en ese momento, no
    # solo una simulación clásica local. Ver "Límite más importante" en
    # docs/project.md: sin esto, un XEB alto a 8-12 qubits es indistinguible
    # de una muestra fabricada clásicamente a partir de la distribución
    # ideal (que este mismo código sabe calcular en milisegundos).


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
    un único job batch (ver flujo recomendado en docs/ARCHITECTURE.md).
    """
    circuits = generate_rcs_batch(num_qubits, depth, num_instances, seed=seed)

    pm = generate_preset_pass_manager(backend=backend, optimization_level=1)
    transpiled = [pm.run(qc) for qc in circuits]

    sampler = SamplerV2(mode=backend)
    job = sampler.run(transpiled, shots=shots)
    # Capturar id + timestamp AQUÍ, inmediatamente tras el envío y antes
    # de bloquear en job.result() — es el momento más temprano posible
    # en el que se puede registrar "esto se envió, a esta hora, con este
    # identificador", útil tanto para simulador (id local) como para
    # hardware real (id de Qiskit Runtime, verificable después).
    job_id = job.job_id()
    submitted_at = datetime.now(timezone.utc).isoformat()
    result = job.result()

    scores = []
    for original, pub_result in zip(circuits, result):
        counts = pub_result.data.c.get_counts()
        ideal_probs = ideal_probabilities(original)
        score = xeb_fidelity(counts, ideal_probs, num_qubits)
        scores.append(CircuitScore(
            circuit=original, counts=counts, xeb_score=score,
            job_id=job_id, submitted_at=submitted_at,
        ))

    return scores
