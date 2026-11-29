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
    seed_source: str = "manual",
) -> dict:
    """Genera un circuito, lo ejecuta y calcula su XEB score en un
    subproceso aparte. Devuelve un dict con `counts`, `xeb_score`,
    `num_gates` y `seed_used`/`seed_source` (y, si `seed_source="public"`,
    `public_block_height`/`public_block_hash`). No incluye la imagen del
    circuito — pídela por separado con `run_circuit_image_isolated`
    (usando el `seed_used` de este resultado) para poder cambiar el color
    del diagrama sin repetir la simulación.

    `seed_source`:
    - `"manual"` (por defecto): usa el entero `seed` dado, sin más — solo
      para reproducibilidad en desarrollo.
    - `"public"`: ignora `seed` y deriva la semilla del hash del último
      bloque de Bitcoin minado (ver `public_seed.py` y D11 en
      docs/DECISIONS.md) — nadie pudo elegir ni predecir qué circuito
      resultaría de antemano, y es verificable por cualquiera.
    """
    return _call_worker(
        {
            "mode": "experiment",
            "num_qubits": num_qubits,
            "depth": depth,
            "shots": shots,
            "seed": seed,
            "seed_source": seed_source,
        }
    )


def run_circuit_image_isolated(
    num_qubits: int, depth: int, seed: int, color_mode: str = "normal"
) -> dict:
    """Redibuja el diagrama de un circuito ya generado (misma seed, por
    tanto idéntico) con otro `color_mode`, sin volver a ejecutarlo en el
    simulador — para cambiar solo el filtro de color de forma barata.

    `color_mode`:
    - `"normal"`: colores por defecto de Qiskit (tema `iqp`).
    - `"highlight_cnot"`: apaga (gris) las rotaciones rx/ry/rz, deja las
      CNOT con su color — para ver claramente el patrón de entrelazamiento
      en "ajedrez".
    - `"highlight_rotations"`: apaga las CNOT, deja las rotaciones con su
      color.

    Devuelve un dict con `circuit_png_b64`.
    """
    return _call_worker(
        {
            "mode": "circuit_image",
            "num_qubits": num_qubits,
            "depth": depth,
            "seed": seed,
            "color_mode": color_mode,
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


def run_bloch_isolated(steps: list[dict]) -> dict:
    """Aplica una secuencia de rotaciones (`{"axis": "rx"|"ry"|"rz",
    "angle": float}`) a un único qubit partiendo de |0⟩, en un subproceso
    aparte. Devuelve un dict con `bloch_png_b64` (imagen de la esfera de
    Bloch resultante), `amplitude_0`/`amplitude_1` (como texto) y
    `prob_0`/`prob_1`.
    """
    return _call_worker({"mode": "bloch", "steps": steps})
