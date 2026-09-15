"""Lanza `cli_worker` como subproceso aparte para aislar todo el trabajo
de Qiskit del hilo en el que corre la interfaz (ver docstring de
`cli_worker.py` para el motivo).

Se usa `subprocess` (no `multiprocessing`) a propósito: al correr dentro
de Streamlit, `multiprocessing` con el método `spawn` re-ejecuta el
script completo de la interfaz dentro del proceso hijo (Streamlit hace
que `__main__` apunte al archivo de la app), lo que falla porque ese
proceso no tiene contexto de sesión de Streamlit. Un subproceso de
Python lanzado por `subprocess` es un intérprete completamente nuevo, sin
esa relación con el proceso padre.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class WorkerError(RuntimeError):
    """El subproceso worker devolvió un error o no devolvió JSON válido."""


def _call_worker(params: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, "-m", "rcs_xeb.cli_worker"],
        input=json.dumps(params),
        capture_output=True,
        text=True,
        cwd=_PROJECT_ROOT,
        timeout=300,
    )
    if proc.returncode != 0:
        raise WorkerError(
            f"El worker terminó con código {proc.returncode}.\n"
            f"stderr:\n{proc.stderr}"
        )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise WorkerError(
            f"El worker no devolvió JSON válido.\nstdout:\n{proc.stdout}\n"
            f"stderr:\n{proc.stderr}"
        ) from exc

    if "error" in payload:
        raise WorkerError(f"Error dentro del worker: {payload['error']}")
    return payload


def run_experiment_isolated(
    num_qubits: int,
    depth: int,
    shots: int,
    seed: int | None = None,
) -> dict:
    """Genera un circuito, lo ejecuta y calcula su XEB score en un
    subproceso aparte. Devuelve un dict con `counts`, `xeb_score`,
    `num_gates` y `circuit_png_b64` (PNG del diagrama del circuito, ya
    codificado en base64 — listo para mostrar con `st.image`).
    """
    return _call_worker(
        {
            "mode": "experiment",
            "num_qubits": num_qubits,
            "depth": depth,
            "shots": shots,
            "seed": seed,
        }
    )


def run_depth_sweep_isolated(
    num_qubits: int, depths: list[int], shots: int, seed: int | None = None
) -> dict:
    """Ejecuta un circuito ideal para cada profundidad en `depths` (mismo
    subproceso, un solo `AerSimulator`). Devuelve un dict con `depths` y
    `scores`, en el mismo orden.
    """
    return _call_worker(
        {
            "mode": "sweep",
            "num_qubits": num_qubits,
            "depths": depths,
            "shots": shots,
            "seed": seed,
        }
    )
