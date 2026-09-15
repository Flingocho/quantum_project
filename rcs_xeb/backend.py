"""Backend intercambiable (simulador <-> QPU real de IBM).

D6 en DECISIONS.md: todo el pipeline debe poder ejecutarse contra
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
