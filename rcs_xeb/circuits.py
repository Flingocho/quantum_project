"""Generador de circuitos de Random Circuit Sampling (RCS).

Ver Bloque 1 de docs/ARCHITECTURE.md y docs/modules/rcs_xeb.md. Capas de puertas de
un qubit aleatorias intercaladas con entrelazamiento en patrón tipo
ajedrez (brickwork), como en los experimentos de RCS/XEB de referencia.
"""

from __future__ import annotations

import numpy as np
from qiskit.circuit import QuantumCircuit

# Rotaciones de un qubit disponibles para cada capa. Deben tener ángulo
# continuo aleatorio (no discreto): un circuito construido solo con
# puertas Clifford (sx/x/y/z/h/cx) es un circuito estabilizador y se
# simula en tiempo polinómico clásico (Gottesman-Knill), lo cual anula
# el propósito de RCS como fuente de dificultad clásica certificable. Al
# elegir el eje al azar pero el ángulo de forma continua en [0, 2π), el
# circuito deja de ser Clifford salvo por un conjunto de medida nula.
_ROTATION_AXES = ("rx", "ry", "rz")


def generate_rcs_circuit(
    num_qubits: int,
    depth: int,
    seed: int | None = None,
) -> QuantumCircuit:
    """Genera un circuito RCS de `num_qubits` qubits y `depth` capas.

    Cada capa aplica una puerta de un qubit aleatoria a cada qubit seguida
    de una capa de puertas de dos qubits en patrón brickwork (pares
    alternos), como en el diseño descrito en docs/ARCHITECTURE.md.

    Parameters
    ----------
    num_qubits:
        Número de qubits del circuito. Rango recomendado 15-25 (ver D4 en
        docs/DECISIONS.md) para que la distribución ideal siga siendo simulable
        clásicamente al calcular XEB.
    depth:
        Número de capas (rondas de puerta de un qubit + entrelazamiento).
    seed:
        Semilla para la generación aleatoria del circuito, para
        reproducibilidad en tests.
    """
    if num_qubits < 2:
        raise ValueError("num_qubits debe ser >= 2")
    if depth < 1:
        raise ValueError("depth debe ser >= 1")

    rng = np.random.default_rng(seed)
    qc = QuantumCircuit(num_qubits, num_qubits)

    for layer in range(depth):
        # Capa de puertas de un qubit aleatorias: eje al azar, ángulo
        # continuo al azar en [0, 2π).
        for qubit in range(num_qubits):
            axis = rng.choice(_ROTATION_AXES)
            angle = float(rng.uniform(0, 2 * np.pi))
            getattr(qc, axis)(angle, qubit)

        # Capa de entrelazamiento en patrón brickwork: alterna el offset
        # de los pares (0,1)-(2,3)-... en capas pares, (1,2)-(3,4)-... en
        # capas impares.
        offset = layer % 2
        for q0 in range(offset, num_qubits - 1, 2):
            qc.cx(q0, q0 + 1)

    qc.measure(range(num_qubits), range(num_qubits))
    return qc


def generate_rcs_batch(
    num_qubits: int,
    depth: int,
    num_instances: int,
    seed: int | None = None,
) -> list[QuantumCircuit]:
    """Genera `num_instances` circuitos RCS independientes.

    Múltiples instancias de circuito son necesarias para promediar el
    cálculo de XEB fidelity de forma estadísticamente significativa (ver
    flujo de ejecución recomendado en docs/ARCHITECTURE.md).
    """
    rng = np.random.default_rng(seed)
    seeds = rng.integers(0, 2**31 - 1, size=num_instances)
    return [
        generate_rcs_circuit(num_qubits, depth, seed=int(s)) for s in seeds
    ]
