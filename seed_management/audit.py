"""Registro de auditoría de una semilla y su verificación por un tercero
(D23 en docs/DECISIONS.md).

`build_audit_record` reúne, en el momento de generar la semilla, todo lo
que hace falta para auditarla después. `verify_audit_record` es lo que
ejecutaría un auditor sobre una semilla ya consumida (exportada con
`SeedStore.export_audit`): recalcula cada paso y dice cuál cuadra y cuál
no, sin fiarse de nada de lo que dice el propio registro.

Qué comprueba:
1. Compromiso: los counts + la sal + los datos del job dan el hash sellado.
2. Sellos: las dos TSA firman ese hash, cada sello verificado solo contra
   la raíz fijada de su TSA, cada TSA una vez y con sellos distintos (D25).
2b. Rekor: el hash está publicado en Rekor, firmado con la clave del
   proyecto fijada en el repo, con la hora firmada por Rekor (D24).
3. Orden: la ronda de drand usada es la primera posterior al sello más
   tardío (TSA y Rekor, + margen). Es lo que impide elegir la semilla.
4. drand: la aleatoriedad de esa ronda es la que publica drand (en línea).
5. Bitcoin: el bloque existe con ese hash y deriva la semilla del circuito.
6. Semilla: SHA-512(counts ‖ drand ‖ Bitcoin) da los bits de la semilla.
7. XEB: el circuito regenerado desde Bitcoin y los counts dan el XEB guardado.
8. Hora de envío (D25): coherente con el sello (el job se envió antes de
   sellar sus counts). Con las credenciales de la cuenta que envió el
   job, además se confirma en IBM: hora de creación, backend y counts.

Qué NO puede comprobar: que los counts salieran de verdad de un ordenador
cuántico (a 8-12 qubits se pueden fabricar, ver "Límite más importante"
en docs/project.md) ni el `job_id`, que solo IBM o la cuenta que lo envió
pueden consultar. El informe lo dice explícitamente.

`audit_completeness` es la otra mitad de D24: enumera todas las entradas
de la clave del proyecto en Rekor y exige que cada una esté en el
registro público de intentos. Es lo que hace visible un intento
descartado en secreto.
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

from rcs_xeb.public_seed import derive_seed_from_hash

from .drand_beacon import (
    DRAND_ROUND_MARGIN_SECONDS,
    DrandBeaconError,
    fetch_drand_round,
    first_round_after,
)
from .extraction import combine_seed_bits
from .rekor_log import (
    RekorEntry,
    RekorError,
    entry_digest,
    fetch_entry,
    list_entry_uuids_for_key,
    pinned_public_pem,
    verify_entry,
)
from .timestamp_commit import (
    TSA_URLS,
    TimestampError,
    TsaToken,
    commitment_digest,
    commitment_payload,
    latest_time,
    verify_timestamp,
)

AUDIT_RECORD_VERSION = "D24-v1"
_BLOCKSTREAM_HEIGHT_URL = "https://blockstream.info/api/block-height/{height}"


def build_audit_record(
    *,
    counts: dict[str, int],
    salt_hex: str,
    job_id: str | None,
    submitted_at: str | None,
    circuit_seed: int,
    block_height: int,
    block_hash: str,
    backend_name: str,
    num_qubits: int,
    depth: int,
    shots: int,
    xeb_score: float,
    tsa_tokens: list[TsaToken],
    rekor_entry: RekorEntry,
    drand_round: int,
    drand_randomness_hex: str,
) -> dict:
    payload = commitment_payload(
        counts, job_id, circuit_seed, block_hash, backend_name, num_qubits, depth, shots, salt_hex
    )
    return {
        "version": AUDIT_RECORD_VERSION,
        "counts": dict(sorted(counts.items())),
        "salt": salt_hex,
        "job_id": job_id,
        "submitted_at": submitted_at,
        "circuit_seed": circuit_seed,
        "block_height": block_height,
        "block_hash": block_hash,
        "backend_name": backend_name,
        "num_qubits": num_qubits,
        "depth": depth,
        "shots": shots,
        "xeb_score": xeb_score,
        "commitment_sha256": commitment_digest(payload),
        "tsa_tokens": [t.to_dict() for t in tsa_tokens],
        "rekor_entry": rekor_entry.to_dict(),
        "drand_round_rule": (
            "primera ronda con hora programada > sello más tardío (TSA y Rekor) "
            f"+ {DRAND_ROUND_MARGIN_SECONDS}s"
        ),
        "drand_round": drand_round,
        "drand_randomness_hex": drand_randomness_hex,
    }


@dataclass
class Check:
    name: str
    ok: bool | None  # None = no comprobable (p. ej. sin conexión o fuera de alcance)
    detail: str


def _fetch_block_hash(height: int, timeout: float = 10.0) -> str:
    resp = requests.get(_BLOCKSTREAM_HEIGHT_URL.format(height=height), timeout=timeout)
    resp.raise_for_status()
    return resp.text.strip()


def commitment_time(tokens: list[TsaToken], rekor_entry: RekorEntry) -> "datetime":
    """Hora del sello más tardío: la ronda de drand tiene que ser
    posterior a las dos TSA y a la publicación en Rekor."""
    return max(latest_time(tokens), rekor_entry.time)


def verify_audit_record(
    record: dict,
    seed_bits_hex: str,
    *,
    online: bool = True,
    check_xeb: bool = True,
    public_pem: bytes | None = None,
    ibm_check: bool = True,
) -> list[Check]:
    """Recalcula cada paso del registro. Devuelve una lista de `Check`;
    la semilla supera la auditoría si ningún `ok` es False."""
    checks: list[Check] = []

    # 1. Compromiso
    payload = commitment_payload(
        record["counts"], record["job_id"], record["circuit_seed"], record["block_hash"],
        record["backend_name"], record["num_qubits"], record["depth"], record["shots"],
        record["salt"],
    )
    digest = commitment_digest(payload)
    checks.append(Check(
        "compromiso", digest == record["commitment_sha256"],
        f"SHA-256 recalculado {digest[:16]}… vs sellado {record['commitment_sha256'][:16]}…",
    ))

    # 2. Sellos
    tokens = [TsaToken.from_dict(t) for t in record["tsa_tokens"]]
    names = [t.tsa_name for t in tokens]
    distinct_tokens = len({t.token_b64 for t in tokens}) == len(tokens)
    checks.append(Check(
        "dos TSA distintas",
        sorted(names) == sorted(TSA_URLS) and distinct_tokens,
        f"TSA presentes: {sorted(names)} (se exige cada una de {sorted(TSA_URLS)} una vez, "
        "con sellos distintos, y cada sello se verifica solo contra la raíz de su TSA)",
    ))
    for t in tokens:
        try:
            when = verify_timestamp(t, record["commitment_sha256"])
            checks.append(Check(f"sello {t.tsa_name}", True, f"firma válida, hora {when.isoformat()}"))
        except TimestampError as exc:
            checks.append(Check(f"sello {t.tsa_name}", False, str(exc)))

    # 2b. Rekor
    public_pem = public_pem if public_pem is not None else pinned_public_pem()
    rekor_entry = None
    if not record.get("rekor_entry"):
        checks.append(Check(
            "publicado en Rekor", False,
            "registro sin entrada de Rekor (anterior a D24): un intento así pudo descartarse en secreto",
        ))
    else:
        rekor_entry = RekorEntry.from_dict(record["rekor_entry"])
        try:
            when = verify_entry(rekor_entry, record["commitment_sha256"], public_pem)
            checks.append(Check(
                "publicado en Rekor", True,
                f"{rekor_entry.instance}, índice {rekor_entry.log_index}, hora firmada {when.isoformat()}",
            ))
        except RekorError as exc:
            checks.append(Check("publicado en Rekor", False, str(exc)))
            rekor_entry = None
        if rekor_entry is not None and online:
            try:
                live = fetch_entry(rekor_entry.instance, rekor_entry.uuid)
                same = (live.body_b64, live.integrated_time) == (
                    rekor_entry.body_b64, rekor_entry.integrated_time
                )
                checks.append(Check("entrada presente en el log de Rekor", same,
                                    f"consultada en {rekor_entry.instance}"))
            except RekorError as exc:
                checks.append(Check("entrada presente en el log de Rekor", None, f"no comprobado: {exc}"))

    # 3. Orden: ronda de drand fijada por regla
    t_commit = commitment_time(tokens, rekor_entry) if rekor_entry else latest_time(tokens)
    expected_round = first_round_after(t_commit)
    checks.append(Check(
        "ronda de drand posterior al sello", expected_round == record["drand_round"],
        f"según la regla toca la ronda {expected_round}; el registro usa la {record['drand_round']}",
    ))

    # 4. drand
    if online:
        try:
            r = fetch_drand_round(record["drand_round"])
            checks.append(Check(
                "aleatoriedad de drand", r.randomness_hex == record["drand_randomness_hex"],
                f"ronda {r.round} publicada por drand",
            ))
        except DrandBeaconError as exc:
            checks.append(Check("aleatoriedad de drand", None, f"no comprobado: {exc}"))
    else:
        checks.append(Check("aleatoriedad de drand", None, "no comprobado (modo sin conexión)"))

    # 5. Bitcoin
    derived = derive_seed_from_hash(record["block_hash"])
    checks.append(Check(
        "semilla del circuito desde Bitcoin", derived == record["circuit_seed"],
        f"derivada {derived} vs registrada {record['circuit_seed']}",
    ))
    if online:
        try:
            real_hash = _fetch_block_hash(record["block_height"])
            checks.append(Check(
                "bloque de Bitcoin", real_hash == record["block_hash"],
                f"bloque #{record['block_height']} en Blockstream",
            ))
        except requests.RequestException as exc:
            checks.append(Check("bloque de Bitcoin", None, f"no comprobado: {exc}"))

    # 6. Semilla
    extra = bytes.fromhex(record["drand_randomness_hex"]) + bytes.fromhex(record["block_hash"])
    bits = combine_seed_bits(record["counts"], extra).hex()
    checks.append(Check(
        "semilla = SHA-512(counts ‖ drand ‖ Bitcoin)", bits == seed_bits_hex,
        "recalculada a partir de los datos públicos y los counts revelados",
    ))

    # 7. XEB
    if check_xeb:
        from rcs_xeb.circuits import generate_rcs_batch
        from rcs_xeb.xeb import ideal_probabilities, xeb_fidelity

        circuit = generate_rcs_batch(
            record["num_qubits"], record["depth"], 1, seed=record["circuit_seed"]
        )[0]
        xeb = xeb_fidelity(record["counts"], ideal_probabilities(circuit), record["num_qubits"])
        checks.append(Check(
            "XEB recalculado", abs(xeb - record["xeb_score"]) < 1e-9,
            f"{xeb:.4f} vs registrado {record['xeb_score']:.4f}",
        ))

    # Lo que queda fuera de alcance, dicho explícitamente
    checks.append(Check(
        "origen cuántico de los counts", None,
        "no verificable a 8-12 qubits (se pueden fabricar por simulación clásica)",
    ))
    checks.extend(_check_ibm_job(record, tokens, ibm_check))
    return checks


def _check_ibm_job(record: dict, tokens: list[TsaToken], ibm_check: bool) -> list[Check]:
    """La hora de envío (`submitted_at`) la declara el equipo. Cualquiera
    puede comprobar que es coherente (el job se envió antes de sellar sus
    counts); confirmarla de verdad exige consultar el job en IBM, que solo
    puede hacer la cuenta que lo envió (o IBM)."""
    from datetime import datetime

    out: list[Check] = []
    submitted = record.get("submitted_at")
    if not submitted:
        return [Check("hora de envío declarada", False, "el registro no declara submitted_at")]
    sub = datetime.fromisoformat(submitted)
    earliest_seal = min(datetime.fromisoformat(t.gen_time) for t in tokens)
    # Las TSA truncan la hora al segundo: 1 s de margen.
    out.append(Check(
        "hora de envío coherente con el sello", (sub - earliest_seal).total_seconds() <= 1.0,
        f"enviado {sub.isoformat()} · primer sello {earliest_seal.isoformat()}",
    ))
    if not ibm_check:
        out.append(Check("job de IBM", None, "no comprobado (desactivado)"))
        return out
    try:
        from qiskit_ibm_runtime import QiskitRuntimeService

        job = QiskitRuntimeService().job(record["job_id"])
        created = job.creation_date
        backend = job.backend().name
        counts = job.result()[0].data.c.get_counts()
    except Exception as exc:  # sin credenciales, sin red, o job ajeno
        out.append(Check(
            "job de IBM", None,
            f"job_id {record['job_id']}: solo verificable por IBM o la cuenta que lo envió "
            f"(aquí: {type(exc).__name__})",
        ))
        return out
    drift = abs((created - sub).total_seconds())
    out.append(Check(
        "job de IBM: hora de envío", drift <= 10.0,
        f"IBM registra la creación a las {created.isoformat()} ({drift:.1f} s de diferencia)",
    ))
    out.append(Check(
        "job de IBM: backend", backend == record["backend_name"],
        f"IBM: {backend} · registro: {record['backend_name']}",
    ))
    out.append(Check(
        "job de IBM: counts", counts == record["counts"],
        f"{sum(counts.values())} tiradas comparadas con los counts comprometidos",
    ))
    return out


def audit_completeness(
    log_entries: list[dict],
    instance: str,
    *,
    public_pem: bytes | None = None,
    fetch=fetch_entry,
    list_uuids=list_entry_uuids_for_key,
    decision_digests: set[str] | None = None,
) -> list[Check]:
    """Todas las entradas de la clave del proyecto en Rekor deben estar
    en el registro público de intentos (`generation_log.json`), aceptadas
    o rechazadas. Una que no esté es un intento que no se declaró.

    La misma clave publica también los registros de decisión (D26,
    `inference_log.json`): `decision_digests` son sus `record_sha256`, que
    cuentan como declarados (no son intentos de generación)."""
    public_pem = public_pem if public_pem is not None else pinned_public_pem()
    seeds_logged = {e.get("commitment_sha256") for e in log_entries if e.get("commitment_sha256")}
    decisions = set(decision_digests or ())
    logged = seeds_logged | decisions
    try:
        uuids = list_uuids(instance, public_pem)
    except RekorError as exc:
        return [Check("completitud en Rekor", None, f"no comprobado: {exc}")]

    published: dict[str, str] = {}
    for uuid in uuids:
        try:
            published[entry_digest(fetch(instance, uuid))] = uuid
        except RekorError as exc:
            return [Check("completitud en Rekor", None, f"no se pudo leer la entrada {uuid}: {exc}")]

    missing = sorted(set(published) - logged)
    checks = [Check(
        "todo compromiso publicado está declarado", not missing,
        f"{len(published)} entradas en Rekor ({instance}); declaradas: {len(seeds_logged)} intentos"
        + (f" y {len(decisions)} decisiones (D26)" if decisions else "")
        + (f"; sin declarar: {[published[d][:16] + '…' for d in missing]}" if missing else ""),
    )]
    not_published = sorted(
        d for e in log_entries
        if (d := e.get("commitment_sha256"))
        and (e.get("rekor") or {}).get("instance") == instance
        and d not in published
    )
    if not_published:
        checks.append(Check(
            "todo intento declarado con Rekor está en Rekor", False,
            f"{len(not_published)} intentos dicen estar en Rekor y el índice no los devuelve",
        ))
    checks.append(Check(
        "alcance del índice de Rekor", None,
        "la búsqueda por clave no tiene garantía criptográfica de completitud; "
        "la garantía fuerte exige monitorizar el log entero",
    ))
    return checks


def audit_passed(checks: list[Check]) -> bool:
    return all(c.ok is not False for c in checks)
