"""Backend intercambiable (simulador <-> QPU real de IBM).

D6 en docs/DECISIONS.md: todo el pipeline debe poder ejecutarse contra
AerSimulator sin tocar la cola real del hackathon, cambiando solo el
objeto backend para correr contra hardware real.
"""

from __future__ import annotations

from qiskit.providers import BackendV2
from qiskit_aer import AerSimulator


def get_simulator_backend(noise_backend_name: str | None = None) -> BackendV2:
    """Backend de simulación, opcionalmente con el modelo de ruido de un
    backend real de IBM (sin consumir cola: solo se usan sus propiedades
    de calibración).

    Parameters
    ----------
    noise_backend_name:
        Si se da, requiere credenciales de IBM Quantum Platform
        configuradas (variable de entorno, ver AGENTS.md) para descargar
        las propiedades de calibración del backend real y construir un
        AerSimulator con ese modelo de ruido. Si es None, simulador ideal
        sin ruido.
    """
    if noise_backend_name is None:
        return AerSimulator()

    from qiskit_ibm_runtime import QiskitRuntimeService

    service = QiskitRuntimeService()
    real_backend = service.backend(noise_backend_name)
    return AerSimulator.from_backend(real_backend)


def get_real_backend(backend_name: str) -> BackendV2:
    """Backend real de IBM Quantum Platform vía Qiskit Runtime.

    Requiere credenciales configuradas por variable de entorno o el
    mecanismo estándar de QiskitRuntimeService — nunca hardcodeadas (ver
    AGENTS.md).
    """
    from qiskit_ibm_runtime import QiskitRuntimeService

    service = QiskitRuntimeService()
    return service.backend(backend_name)


def pick_backend_by_layout_calibration(circuit, candidate_names: list[str]) -> tuple[str, dict]:
    """Elige, de entre `candidate_names`, el backend cuyo *layout físico
    concreto* para ESTE circuito tiene menor error medio de puerta de
    dos qubits — no el promedio de todo el chip.

    Por qué no basta el promedio del chip (encontrado con datos reales,
    no asumido): comparando `ibm_kingston` y `ibm_marrakesh` el
    2026-09-28, `ibm_kingston` tenía **menor** error medio en todo el
    chip (0.031 vs. 0.051) pese a fallar 13/13 intentos ese día frente a
    los éxitos de `ibm_marrakesh` — el promedio global no predice el
    rendimiento real, porque el transpilador solo usa un puñado de
    qubits/acopladores concretos, y esos pueden estar muy por encima o
    por debajo de la media del chip. La regla correcta mira el layout
    que el transpilador elegiría de verdad para ESTE circuito en CADA
    backend candidato, y compara el error medio de justo esos
    acopladores.

    Es una regla fijada de antemano y aplicada por código, no una
    elección humana después de ver resultados (D22 en docs/DECISIONS.md) —
    transpila contra cada candidato y decide antes de enviar nada a
    ejecución real.

    Devuelve `(nombre_elegido, detalle)`, con `detalle` un dict
    `{nombre: error_medio_del_layout}` de todos los candidatos, para
    dejar rastro de la comparación completa, no solo del ganador.
    """
    from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager

    from qiskit_ibm_runtime import QiskitRuntimeService

    service = QiskitRuntimeService()
    detail: dict[str, float | None] = {}

    for name in candidate_names:
        backend = service.backend(name)
        pm = generate_preset_pass_manager(backend=backend, optimization_level=1)
        transpiled = pm.run(circuit)
        props = backend.properties()

        pairs_used = set()
        for instr in transpiled.data:
            if instr.operation.num_qubits == 2:
                pairs_used.add(tuple(transpiled.find_bit(q).index for q in instr.qubits))

        errors = []
        for pair in pairs_used:
            for g in props.gates:
                if tuple(g.qubits) in (pair, pair[::-1]) and len(g.qubits) == 2:
                    for p in g.parameters:
                        if p.name == "gate_error":
                            errors.append(p.value)

        detail[name] = (sum(errors) / len(errors)) if errors else None

    valid = {k: v for k, v in detail.items() if v is not None}
    if not valid:
        raise RuntimeError(
            f"No se pudo calcular el error de layout para ningún candidato: {candidate_names}"
        )
    chosen = min(valid, key=valid.get)
    return chosen, detail
