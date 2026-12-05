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
hecho en ese margen. Ver "Límite más importante" en `docs/project.md` —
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
`docs/project.md`) — supuestos independientes, así que un atacante
necesita comprometer los dos, no uno solo, para predecir la semilla
resultante. Ni siquiera es necesario que ambos supuestos sean
individualmente perfectos: basta con que no fallen a la vez.

## Compromiso de los counts antes de drand (D23)

Tras ejecutar el circuito, el hash de los counts (con una sal y los
datos del job) se sella en dos autoridades de sellado de tiempo RFC 3161
independientes, y la ronda de drand que se combina es la primera cuya
hora programada es posterior al sello más tardío. Así el operador fija
los counts sin saber qué ronda de drand saldrá: aunque los fabricara, no
podría elegir la semilla. Ver `seed_management/timestamp_commit.py` y
`seed_management/audit.py` (verificación por un tercero, tras consumir
la semilla, con `seed_pool/verify_seed.py`).

## Publicación del compromiso en Rekor (D24)

Además de las TSA, cada compromiso se firma con la clave del proyecto y
se publica en Rekor (registro de transparencia público, de solo añadir)
antes de la ronda de drand, que pasa a ser la primera posterior al más
tardío de los tres sellos. Así un intento no se puede descartar en
secreto tras ver drand: el auditor enumera todas las entradas de la
clave en Rekor y exige que estén en este registro
(`seed_pool/verify_seed.py --completeness`). Hardware real → Rekor de
producción; `--simulator` → Rekor staging. La primera vez hay que crear
la clave: `generate_pool.py --init-rekor-key`.

Ejecutar:
    ./.venv/bin/python3 seed_pool/generate_pool.py              # hardware real de IBM
    ./.venv/bin/python3 seed_pool/generate_pool.py --simulator  # AerSimulator ideal (D6)

El modo simulador usa un almacén y un registro aparte
(`seed_management/.seed_store_simulator/`, `generation_log_simulator.json`):
sus semillas nunca se mezclan con la reserva de hardware real.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rcs_xeb.backend import (
    get_real_backend,
    get_simulator_backend,
    pick_backend_by_layout_calibration,
)
from rcs_xeb.circuits import generate_rcs_batch
from rcs_xeb.experiment import run_experiment
from rcs_xeb.public_seed import get_public_seed
from seed_management.audit import build_audit_record, commitment_time
from seed_management.drand_beacon import DrandBeaconError, first_round_after, wait_for_drand_round
from seed_management.extraction import SeedExtractionError, extract_xeb_validated_seed
from seed_management.rekor_log import RekorError, init_signing_key, load_signing_key, publish_commitment
from seed_management.store import SeedStore
from seed_management.timestamp_commit import (
    TimestampError,
    commitment_digest,
    commitment_payload,
    new_salt,
    timestamp_with_all_tsas,
)

NUM_QUBITS = 8
DEPTH = 16
SHOTS = 2000
NUM_ATTEMPTS = 30  # fijo, pre-comprometido antes de lanzar — no se ajusta
# según cuántos intentos certifiquen (ver "Política de intentos" arriba).
# Subido de 20 a 30 el 2026-11-28, ANTES de lanzar el primer lote D23+D24,
# por el rendimiento del ~10% observado en D22.
NUM_ATTEMPTS_SIMULATOR = 3  # modo --simulator: solo para probar el flujo.

# Los tres backends de 156 qubits (generación Heron) a los que da acceso
# la cuenta — fijos aquí, no descubiertos dinámicamente, para que la
# lista de candidatos en sí también esté decidida de antemano.
CANDIDATE_BACKENDS = ["ibm_marrakesh", "ibm_kingston", "ibm_fez"]

LOG_PATH = Path(__file__).resolve().parent / "generation_log.json"
SIMULATOR_LOG_PATH = Path(__file__).resolve().parent / "generation_log_simulator.json"
SIMULATOR_STORE_DIR = (
    Path(__file__).resolve().parent.parent / "seed_management" / ".seed_store_simulator"
)

PROTOCOL_VERSION = "D24-tsa-rekor-commit-before-drand"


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
    global LOG_PATH
    parser = argparse.ArgumentParser(description="Genera la reserva de semillas validadas por XEB.")
    parser.add_argument(
        "--simulator", action="store_true",
        help="AerSimulator ideal, con almacén y registro aparte (D6).",
    )
    parser.add_argument(
        "--init-rekor-key", action="store_true",
        help="crea la clave del proyecto para Rekor (solo la primera vez) y sale.",
    )
    args = parser.parse_args()

    if args.init_rekor_key:
        init_signing_key()
        print("Clave creada. Versiona seed_management/rekor_public_key.pem; "
              "la privada (.rekor_signing_key.pem) no se versiona nunca.")
        return

    # Antes de gastar cuota: sin la clave del proyecto no se puede publicar
    # en Rekor, y sin Rekor no se genera ninguna semilla (D24).
    rekor_key = load_signing_key()
    rekor_instance = "staging" if args.simulator else "production"

    if args.simulator:
        LOG_PATH = SIMULATOR_LOG_PATH
        store = SeedStore(storage_dir=SIMULATOR_STORE_DIR)
        num_attempts = NUM_ATTEMPTS_SIMULATOR
        print("MODO SIMULADOR — AerSimulator ideal; semillas y registro aparte.")
    else:
        store = SeedStore()
        num_attempts = NUM_ATTEMPTS

    existing_before = len(store.list_metadata())
    print(f"Semillas ya en la reserva antes de empezar: {existing_before}")
    print(f"Intentos comprometidos para esta corrida: {num_attempts} (fijo)")
    if not args.simulator:
        print(f"Backends candidatos: {CANDIDATE_BACKENDS}")
    print()

    saved = 0
    total_real_seconds = 0.0
    all_latencies: list[float] = []

    for attempt in range(1, num_attempts + 1):
        print(f"== Intento {attempt}/{num_attempts} ==")
        t_commit = datetime.now(timezone.utc).isoformat()
        pub = get_public_seed(timeout=15.0)

        # Selección de backend POR REGLA, no a mano (D22 en
        # docs/DECISIONS.md): transpila este circuito concreto contra los
        # tres candidatos y compara el error medio de puerta de dos
        # qubits solo de los acopladores que ESE layout usaría — no el
        # promedio de todo el chip, que no predijo el rendimiento real
        # observado el 2026-09-28 (ibm_kingston tenía menor error medio
        # de chip que ibm_marrakesh y aun así falló 13/13 intentos).
        # Decidido por código, antes de saber el resultado de este
        # intento — no una elección humana después de ver fallar otros.
        if args.simulator:
            backend = get_simulator_backend()
            backend_name, layout_errors = "aer_simulator", None
        else:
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
        # importante" en docs/project.md), y podría probar muchos counts
        # falsos hasta que el hash combinado le conviniera: la
        # combinación no estorbaría nada. Con este orden, los counts ya
        # están fijados cuando se pide drand.
        #
        # D23 cierra el hueco que D20 dejaba abierto: el orden ya no
        # depende de que el equipo diga la verdad. Tras ejecutar, los
        # counts se sellan en dos TSA y la ronda de drand es la primera
        # posterior al sello, así que un tercero puede comprobar que los
        # counts se fijaron antes de que existiera esa ronda.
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
            "backend_selection_candidates": None if args.simulator else CANDIDATE_BACKENDS,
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
            "protocol_version": PROTOCOL_VERSION,
            "commitment_sha256": None,
            "tsa_times": None,
            "tsa_tokens": None,
            "rekor": None,
            "later_invalidated": False,  # ver D20/D22 en docs/DECISIONS.md —
            # si una revisión futura invalida este protocolo, se marca
            # aquí explícitamente en vez de dejarlo ambiguo; la entrada
            # del log NUNCA se borra, solo se etiqueta (ver "Historial"
            # en seed_pool/README.md).
        }

        # Compromiso: hash de counts + sal + datos del job, sellado en las
        # dos TSA. Si falla cualquiera, el intento se pierde (ya gastó
        # cuota) pero queda registrado: nunca se combina sin sello.
        salt = new_salt()
        digest = commitment_digest(commitment_payload(
            score.counts, score.job_id, pub.seed, pub.block_hash, backend_name,
            NUM_QUBITS, DEPTH, SHOTS, salt,
        ))
        entry["commitment_sha256"] = digest
        try:
            tokens = timestamp_with_all_tsas(digest)
        except TimestampError as exc:
            print(f"  RECHAZADA (sin sello de tiempo, no se combina): {exc}\n")
            entry["accepted"] = False
            entry["rejection_reason"] = f"sello de tiempo fallido: {exc}"
            append_one(entry)
            continue
        entry["tsa_times"] = {t.tsa_name: t.gen_time for t in tokens}
        entry["tsa_tokens"] = [t.to_dict() for t in tokens]
        print(f"  Compromiso {digest[:16]}… sellado: {entry['tsa_times']}")

        # Publicación en Rekor ANTES de la ronda de drand (D24): a partir
        # de aquí el intento es público y no se puede descartar en secreto.
        try:
            rekor_entry = publish_commitment(digest, rekor_instance, key=rekor_key)
        except RekorError as exc:
            print(f"  RECHAZADA (no publicada en Rekor, no se combina): {exc}\n")
            entry["accepted"] = False
            entry["rejection_reason"] = f"publicación en Rekor fallida: {exc}"
            append_one(entry)
            continue
        entry["rekor"] = {
            "instance": rekor_entry.instance, "uuid": rekor_entry.uuid,
            "log_index": rekor_entry.log_index, "integrated_time": rekor_entry.integrated_time,
        }
        print(f"  Publicado en Rekor ({rekor_instance}): índice {rekor_entry.log_index}, "
              f"{rekor_entry.integrated_time}")

        # La ronda la fija la regla, no se elige: la primera posterior al
        # sello más tardío (TSA y Rekor). Hay que esperar a que se publique
        # (≤ ~30 s).
        target_round = first_round_after(commitment_time(tokens, rekor_entry))
        try:
            drand_round = wait_for_drand_round(target_round)
        except DrandBeaconError as exc:
            print(f"  RECHAZADA (drand inalcanzable, no se combina): {exc}\n")
            entry["accepted"] = False
            entry["rejection_reason"] = f"drand inalcanzable: {exc}"
            append_one(entry)
            continue
        print(f"  drand ronda #{drand_round.round} (primera posterior al sello)")
        entry["drand_round"] = drand_round.round
        entry["drand_randomness_hex"] = drand_round.randomness_hex

        extra_entropy = drand_round.randomness_bytes + bytes.fromhex(pub.block_hash)
        extra_entropy_sources = [
            f"drand:round={drand_round.round}",
            f"bitcoin:height={pub.block_height}",
        ]
        audit_record = build_audit_record(
            counts=score.counts, salt_hex=salt, job_id=score.job_id,
            submitted_at=score.submitted_at, circuit_seed=pub.seed,
            block_height=pub.block_height, block_hash=pub.block_hash,
            backend_name=backend_name, num_qubits=NUM_QUBITS, depth=DEPTH, shots=SHOTS,
            xeb_score=score.xeb_score, tsa_tokens=tokens, rekor_entry=rekor_entry,
            drand_round=drand_round.round, drand_randomness_hex=drand_round.randomness_hex,
        )

        try:
            xeb_seed = extract_xeb_validated_seed(
                counts=score.counts, xeb_score=score.xeb_score,
                num_qubits=NUM_QUBITS, depth=DEPTH,
                backend_name=backend_name, circuit_seed_source=pub.source,
                extra_entropy=extra_entropy, extra_entropy_sources=extra_entropy_sources,
                audit_record=audit_record,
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

    print(f"== Hecho — {saved}/{num_attempts} intentos validaron (los {num_attempts} quedaron "
          f"registrados en {LOG_PATH.name}, aceptados o no) ==")
    print(f"Tiempo total de ejecución real acumulado en esta corrida: {total_real_seconds:.1f}s")
    if all_latencies:
        print(f"Latencia bloque→envío — min={min(all_latencies):.3f}s  "
              f"max={max(all_latencies):.3f}s  media={sum(all_latencies)/len(all_latencies):.3f}s")
    if not args.simulator:
        # Cada intento ya está en Rekor: el registro se publica ahora, antes
        # de consumir ninguna semilla de esta tanda (completitud, D24).
        from publicar_registro import RegistroError, publicar
        try:
            h = publicar()
            print(f"Registro publicado en auditable-randomness-log: {h or 'sin cambios'}")
        except RegistroError as exc:
            print(f"AVISO: registro NO publicado ({exc}). Publícalo antes de consumir: "
                  "./.venv/bin/python3 seed_pool/publicar_registro.py")
    print(f"Semillas totales en la reserva ahora: {len(store.list_metadata())}")
    for meta in store.list_metadata():
        if not meta["consumed"]:
            print(f"  {meta['id']}  xeb={meta['xeb_score']:.3f}  "
                  f"backend={meta['backend_name']}  qubits={meta['num_qubits']}  "
                  f"depth={meta['depth']}  created={meta['created_at']}")


if __name__ == "__main__":
    main()
