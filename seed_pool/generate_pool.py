"""Genera una reserva de semillas validadas por XEB desde hardware REAL de
IBM y las guarda en la reserva cifrada de consumo único
(`seed_management/store.py`) — pensada para la demostración en vivo:
consumir semillas ya validadas por XEB de antemano, sin depender de una
llamada de red a IBM Quantum Platform ni de tiempo de cola en pleno
pitch.

Cada semilla generada aquí es un evento de validación real e
independiente (circuito ejecutado, XEB calculado, semilla extraída) —
no una copia ni una reutilización de las de `hardware_comparison/`.
Parámetros conservadores (8 qubits, profundidad 16) porque ya están
validados como fiables en `hardware_comparison/README.md` (XEB=0.928,
frente al 0.574, mucho más cerca del límite, a 12/20) — para una
reserva operativa interesa maximizar la probabilidad de que cada intento
valide, no explorar el límite superior.

## Política de intentos — por qué NUM_ATTEMPTS es fijo, no adaptativo

Versión anterior de este script: reintentaba hasta conseguir
TARGET_POOL_SIZE semillas válidas, descartando en silencio (solo por
consola, sin registro permanente) las que no certificaban. Una revisión
externa señaló, correctamente, que ese patrón — lanzar varias veces y
quedarse con lo que convenga — es indistinguible de la selección
retrospectiva favorable que el compromiso de Bitcoin (D11) pretendía
evitar en primer lugar, aunque nunca se haya usado con esa intención.

Ahora: se hace un número FIJO de intentos, decidido antes de empezar, y
CADA intento (acepte o rechace) queda en `generation_log.json` de forma
permanente — nunca se descarta nada del registro. Solo cambia si un
intento concreto llega a guardarse en la reserva cifrada; el hecho de
que ese intento ocurrió, con su XEB y su motivo de rechazo si lo hubo,
queda igual.

## Latencia bloque→envío — qué mide y qué NO demuestra

Se registra el tiempo entre fijar la semilla pública (bloque de Bitcoin)
y el envío del job a IBM (`t_commit` → `t_submit`). Una latencia corta
es indicio de que no hubo una ventana de tiempo cómoda para, tras ver el
circuito, simularlo clásicamente y fabricar una respuesta antes de
"comprometerse" — pero NO es una prueba criptográfica: a 8-12 qubits
simular la distribución ideal toma milisegundos, así que una latencia de
varios segundos (dominada por red/transpilación, no por cómputo) no
descarta que alguien con acceso a este mismo código pudiera haberlo
hecho en ese margen. Ver "Límite más importante" en `../project.md` —
esta medición ayuda, no cierra el problema por completo; solo el
protocolo completo de Certified Randomness con ventana de reto-respuesta
lo cerraría (D4, fuera de alcance).

## Combinación con drand — segunda fuente independiente (D19)

Cada semilla ya no depende solo de la medición cuántica: se mezcla por
hash con una ronda pública de drand (League of Entropy) y con el mismo
hash de Bitcoin que decide el circuito — `seed = SHA-512(counts_cuánticos
‖ ronda_drand ‖ hash_bitcoin)`. Ver `seed_management/drand_beacon.py`
para el razonamiento completo: drand depende de la dificultad del
logaritmo discreto (rompible por un ordenador cuántico tolerante a
fallos), la medición cuántica depende de la dificultad de simular el
circuito clásicamente (ver el límite de esa dificultad a esta escala en
`../project.md`) — supuestos independientes, así que un atacante
necesita comprometer los dos, no uno solo, para predecir la semilla
resultante. Ni siquiera es necesario que ambos supuestos sean
individualmente perfectos: basta con que no fallen a la vez.

Ejecutar: ./.venv/bin/python3 seed_pool/generate_pool.py
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rcs_xeb.backend import get_real_backend, pick_backend_by_layout_calibration
from rcs_xeb.circuits import generate_rcs_batch
from rcs_xeb.experiment import run_experiment
from rcs_xeb.public_seed import get_public_seed
from seed_management.drand_beacon import DrandBeaconError, fetch_latest_drand_round
from seed_management.extraction import SeedExtractionError, extract_xeb_validated_seed
from seed_management.store import SeedStore

NUM_QUBITS = 8
DEPTH = 16
SHOTS = 2000
NUM_ATTEMPTS = 20  # fijo, pre-comprometido antes de lanzar — no se ajusta
# según cuántos intentos certifiquen (ver "Política de intentos" arriba).

# Los tres backends de 156 qubits (generación Heron) a los que da acceso
# la cuenta — fijos aquí, no descubiertos dinámicamente, para que la
# lista de candidatos en sí también esté decidida de antemano.
CANDIDATE_BACKENDS = ["ibm_marrakesh", "ibm_kingston", "ibm_fez"]

LOG_PATH = Path(__file__).resolve().parent / "generation_log.json"


def load_log() -> list[dict]:
    if LOG_PATH.exists():
        return json.loads(LOG_PATH.read_text())
    return []


def append_one(entry: dict) -> None:
    """Añade UNA entrada al registro existente, escribiendo a disco de
    inmediato — nunca sobrescribe ni recorta lo que ya había. Se llama
    tras cada intento, no al final de la corrida: si algo interrumpe el
    script a mitad (p.ej. drand inalcanzable), los intentos ya hechos no
    se pierden."""
    log = load_log()
    log.append(entry)
    LOG_PATH.write_text(json.dumps(log, indent=2, ensure_ascii=False))


def main() -> None:
    store = SeedStore()

    existing_before = len(store.list_metadata())
    print(f"Semillas ya en la reserva antes de empezar: {existing_before}")
    print(f"Intentos comprometidos para esta corrida: {NUM_ATTEMPTS} (fijo)")
    print(f"Backends candidatos: {CANDIDATE_BACKENDS}\n")

    saved = 0
    total_real_seconds = 0.0
    all_latencies: list[float] = []

    for attempt in range(1, NUM_ATTEMPTS + 1):
        print(f"== Intento {attempt}/{NUM_ATTEMPTS} ==")
        t_commit = datetime.now(timezone.utc).isoformat()
        pub = get_public_seed(timeout=15.0)

        # Selección de backend POR REGLA, no a mano (D22 en
        # DECISIONS.md): transpila este circuito concreto contra los
        # tres candidatos y compara el error medio de puerta de dos
        # qubits solo de los acopladores que ESE layout usaría — no el
        # promedio de todo el chip, que no predijo el rendimiento real
        # observado el 2026-09-28 (ibm_kingston tenía menor error medio
        # de chip que ibm_marrakesh y aun así falló 13/13 intentos).
        # Decidido por código, antes de saber el resultado de este
        # intento — no una elección humana después de ver fallar otros.
        circuit_preview = generate_rcs_batch(NUM_QUBITS, DEPTH, 1, seed=pub.seed)[0]
        backend_name, layout_errors = pick_backend_by_layout_calibration(
            circuit_preview, CANDIDATE_BACKENDS
        )
        print(f"  Backend elegido por calibración de layout: {backend_name} "
              f"(errores medios por candidato: {layout_errors})")
        backend = get_real_backend(backend_name)

        # Orden deliberado — ejecutar el circuito ANTES de pedir la
        # ronda de drand, no después. Si se pidiera drand primero, el
        # operador (el adversario de este proyecto) conocería las dos
        # fuentes "de confianza" antes de fijar la única fuente que
        # puede fabricar a esta escala (los counts — ver "Límite más
        # importante" en ../project.md), y podría probar muchos counts
        # falsos hasta que el hash combinado le conviniera: la
        # combinación no estorbaría nada. Con este orden, los counts ya
        # están fijados cuando se pide drand.
        #
        # Mitigación PARCIAL, no completa — así lo dice ../project.md
        # sin suavizarlo: nada impide, hoy, que quien ejecuta este
        # script vea el resultado de drand igualmente antes de sellar
        # los counts en algún sitio público, porque no hay compromiso
        # verificable por un tercero de cuándo se fijaron realmente
        # (mismo hueco que el de job_id/timestamp autorreportados). La
        # solución completa (publicar un compromiso de los counts
        # anclado externamente, p.ej. vía OpenTimestamps, antes de que
        # exista la ronda de drand elegida) no está implementada — ver
        # D20 en DECISIONS.md.
        t0 = time.perf_counter()
        scores = run_experiment(
            num_qubits=NUM_QUBITS, depth=DEPTH, num_instances=1,
            shots=SHOTS, backend=backend, seed=pub.seed,
        )
        elapsed = time.perf_counter() - t0
        total_real_seconds += elapsed
        score = scores[0]
        t_result = datetime.now(timezone.utc).isoformat()

        latency_commit_to_submit = None
        if score.submitted_at is not None:
            latency_commit_to_submit = (
                datetime.fromisoformat(score.submitted_at) - datetime.fromisoformat(t_commit)
            ).total_seconds()
            all_latencies.append(latency_commit_to_submit)

        print(f"  Bloque #{pub.block_height}  XEB={score.xeb_score:.4f}  ({elapsed:.1f}s)")
        print(f"  job_id={score.job_id}  enviado={score.submitted_at}")
        if latency_commit_to_submit is not None:
            print(f"  latencia bloque→envío: {latency_commit_to_submit:.3f}s")

        entry = {
            "attempt": attempt,
            "t_commit": t_commit,
            "block_height": pub.block_height,
            "block_hash": pub.block_hash,
            "circuit_seed": pub.seed,
            "drand_round": None,
            "drand_randomness_hex": None,
            "backend_name": backend_name,
            "backend_selection_candidates": CANDIDATE_BACKENDS,
            "backend_selection_layout_errors": layout_errors,
            "num_qubits": NUM_QUBITS,
            "depth": DEPTH,
            "shots": SHOTS,
            "job_id": score.job_id,
            "submitted_at": score.submitted_at,
            "t_result": t_result,
            "latency_commit_to_submit_seconds": latency_commit_to_submit,
            "execution_elapsed_seconds": elapsed,
            "xeb_score": score.xeb_score,
            "accepted": None,  # se rellena abajo
            "rejection_reason": None,
            "seed_id": None,
            "protocol_version": "D22-calibration-select",
            "later_invalidated": False,  # ver D20/D22 en DECISIONS.md —
            # si una revisión futura invalida este protocolo, se marca
            # aquí explícitamente en vez de dejarlo ambiguo; la entrada
            # del log NUNCA se borra, solo se etiqueta (ver "Historial"
            # en seed_pool/README.md).
        }

        # AHORA se pide drand — los counts ya están fijados (ver el
        # comentario de más arriba sobre por qué el orden importa). Si
        # drand no responde, este intento concreto se pierde (ya gastó
        # cuota real) pero queda registrado igual, con lo que sí se
        # obtuvo — nunca se pierde el intento entero por un fallo de la
        # segunda fuente, ni se genera una semilla combinada a medias
        # sin decirlo.
        try:
            drand_round = fetch_latest_drand_round(timeout=10.0)
        except DrandBeaconError as exc:
            print(f"  RECHAZADA (drand inalcanzable, no se combina): {exc}\n")
            entry["accepted"] = False
            entry["rejection_reason"] = f"drand inalcanzable: {exc}"
            append_one(entry)
            continue
        print(f"  drand ronda #{drand_round.round}")
        entry["drand_round"] = drand_round.round
        entry["drand_randomness_hex"] = drand_round.randomness_hex

        extra_entropy = drand_round.randomness_bytes + bytes.fromhex(pub.block_hash)
        extra_entropy_sources = [
            f"drand:round={drand_round.round}",
            f"bitcoin:height={pub.block_height}",
        ]

        try:
            xeb_seed = extract_xeb_validated_seed(
                counts=score.counts, xeb_score=score.xeb_score,
                num_qubits=NUM_QUBITS, depth=DEPTH,
                backend_name=backend_name, circuit_seed_source=pub.source,
                extra_entropy=extra_entropy, extra_entropy_sources=extra_entropy_sources,
            )
        except SeedExtractionError as exc:
            print(f"  RECHAZADA: {exc}\n")
            entry["accepted"] = False
            entry["rejection_reason"] = str(exc)
            append_one(entry)
            continue

        store.save(xeb_seed)
        saved += 1
        entry["accepted"] = True
        entry["seed_id"] = xeb_seed.id
        append_one(entry)
        print(f"  Guardada: id={xeb_seed.id} (combinada con drand #{drand_round.round} "
              f"+ Bitcoin #{pub.block_height})\n")

    print(f"== Hecho — {saved}/{NUM_ATTEMPTS} intentos validaron (los {NUM_ATTEMPTS} quedaron "
          f"registrados en {LOG_PATH.name}, aceptados o no) ==")
    print(f"Tiempo total de ejecución real acumulado en esta corrida: {total_real_seconds:.1f}s")
    if all_latencies:
        print(f"Latencia bloque→envío — min={min(all_latencies):.3f}s  "
              f"max={max(all_latencies):.3f}s  media={sum(all_latencies)/len(all_latencies):.3f}s")
    print(f"Semillas totales en la reserva ahora: {len(store.list_metadata())}")
    for meta in store.list_metadata():
        if not meta["consumed"]:
            print(f"  {meta['id']}  xeb={meta['xeb_score']:.3f}  "
                  f"backend={meta['backend_name']}  qubits={meta['num_qubits']}  "
                  f"depth={meta['depth']}  created={meta['created_at']}")


if __name__ == "__main__":
    main()
