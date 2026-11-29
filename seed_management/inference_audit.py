"""Verificación de una decisión registrada de la defensa (D26).

Para una entrada de `seed_pool/inference_log.json`, con la semilla ya
consumida y su auditoría publicada en `seed_pool/auditorias/`:

1. Registro: su hash es el publicado.
2. Rekor: el registro está publicado, firmado con la clave del proyecto,
   y Rekor lo integró a la hora de la decisión (no después).
3. Semilla: supera su propia auditoría (D23-D25) y es la que dice el
   registro (mismo compromiso).
4. Orden: es la siguiente semilla en el orden de generación; no se saltó
   ninguna (las consumidas fuera de una decisión, p. ej. en pruebas,
   tienen que estar publicadas en `seed_pool/auditorias/`).
5. Modelo: los pesos guardados dan la huella registrada.
6. Foto: la imagen guardada da el hash registrado.
7. Ruido y decisión: regenerando el ruido desde la semilla revelada, el
   hash del ruido y los votos coinciden con los publicados.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import torch

from .audit import Check, audit_passed, verify_audit_record
from . import inference_log as il
from .inference_log import (
    HashingDrbg,
    generation_order,
    load_model,
    model_fingerprint,
    record_digest,
    tensor_sha256,
)
from .rekor_log import RekorEntry, RekorError, pinned_public_pem, verify_entry

# La publicación en Rekor sale justo tras decidir; más de 5 min sería
# sospechoso (registro fabricado a posteriori).
MAX_PUBLISH_DELAY_S = 300


def verify_inference(
    entry: dict,
    log: list[dict],
    *,
    audits_dir: Path | None = None,
    models_dir: Path | None = None,
    inputs_dir: Path | None = None,
    generation_log_path: Path | None = None,
    public_pem: bytes | None = None,
    online: bool = True,
    seed_audit_kwargs: dict | None = None,
) -> list[Check]:
    from dp_smoothing.smoothing import randomized_smoothing_predict
    from seed_management.drbg import HmacDrbg

    # Rutas resueltas al llamar, no al importar (los tests las redirigen).
    audits_dir = audits_dir or il.AUDITS_DIR
    models_dir = models_dir or il.MODELS_DIR
    inputs_dir = inputs_dir or il.INPUTS_DIR
    generation_log_path = generation_log_path or il.GENERATION_LOG_PATH
    rec = entry["record"]
    checks: list[Check] = []

    # 1. Registro
    digest = record_digest(rec)
    checks.append(Check("registro íntegro", digest == entry["record_sha256"],
                        f"SHA-256 recalculado {digest[:16]}…"))

    # 2. Rekor
    public_pem = public_pem if public_pem is not None else pinned_public_pem()
    if not entry.get("rekor_entry"):
        checks.append(Check("registro publicado en Rekor", False,
                            f"no publicado: {entry.get('publish_error')}"))
    else:
        try:
            r = RekorEntry.from_dict(entry["rekor_entry"])
            when = verify_entry(r, entry["record_sha256"], public_pem)
            delay = (when - datetime.fromisoformat(rec["decided_at"])).total_seconds()
            checks.append(Check(
                "registro publicado en Rekor al decidir", -5 <= delay <= MAX_PUBLISH_DELAY_S,
                f"{r.instance}, índice {r.log_index}, {max(delay, 0):.0f} s después de la decisión",
            ))
        except RekorError as exc:
            checks.append(Check("registro publicado en Rekor al decidir", False, str(exc)))

    # 3. Semilla
    audit_path = audits_dir / f"{rec['seed_id']}.json"
    if not audit_path.exists():
        checks.append(Check("auditoría de la semilla", False, f"no está publicada ({audit_path.name})"))
        return checks
    seed = json.loads(audit_path.read_text())
    seed_checks = verify_audit_record(
        seed["audit_record"], seed["seed_bits_hex"], online=online, **(seed_audit_kwargs or {})
    )
    checks.append(Check(
        "auditoría de la semilla", audit_passed(seed_checks),
        "supera D23-D25" if audit_passed(seed_checks)
        else f"falla: {[c.name for c in seed_checks if c.ok is False]}",
    ))
    checks.append(Check(
        "semilla = la del registro",
        seed["audit_record"]["commitment_sha256"] == rec["seed_commitment_sha256"],
        f"compromiso {rec['seed_commitment_sha256'][:16]}…",
    ))

    # 4. Orden fijo de consumo
    order = generation_order(generation_log_path)
    if rec["seed_id"] in order:
        used_before = {e["record"]["seed_id"] for e in log if e["record"]["sequence"] < rec["sequence"]}
        used_in_inference = {e["record"]["seed_id"] for e in log}
        burned = {p.stem for p in audits_dir.glob("*.json")} - used_in_inference
        expected = next((s for s in order if s not in used_before and s not in burned), None)
        skipped = [s for s in order[: order.index(rec["seed_id"])]
                   if s not in used_before and s not in burned]
        checks.append(Check(
            "siguiente semilla en orden", expected == rec["seed_id"] and not skipped,
            f"tocaba {expected[:8] if expected else '—'}…; consumidas fuera de una decisión "
            f"y publicadas: {len(burned)}" + (f"; saltadas sin publicar: {len(skipped)}" if skipped else ""),
        ))
    else:
        checks.append(Check("siguiente semilla en orden", False,
                            "la semilla no está en el registro de generación D24"))

    # 5. Modelo y 6. foto
    try:
        model = load_model(rec["model_sha256"], models_dir)
        fp = model_fingerprint(model)
        checks.append(Check("modelo = el registrado", fp == rec["model_sha256"], f"huella {fp[:16]}…"))
    except (OSError, RuntimeError) as exc:
        checks.append(Check("modelo = el registrado", False, f"no se pudo cargar: {exc}"))
        return checks
    try:
        image = torch.load(inputs_dir / f"{rec['input_sha256'][:16]}.pt")
        sha = tensor_sha256(image)
        checks.append(Check("foto = la registrada", sha == rec["input_sha256"], f"hash {sha[:16]}…"))
    except OSError as exc:
        checks.append(Check("foto = la registrada", False, f"no se pudo cargar: {exc}"))
        return checks

    # 7. Ruido y decisión, recalculados desde la semilla revelada
    drbg = HashingDrbg(HmacDrbg(entropy=bytes.fromhex(seed["seed_bits_hex"])).generate)
    result = randomized_smoothing_predict(
        model, image, drbg.generate, sigma=rec["sigma"], num_samples=rec["num_samples"], num_examples=0,
    )
    checks.append(Check(
        "ruido = el derivado de la semilla", drbg.sha256 == rec["noise_sha256"],
        f"{drbg.num_bytes} bytes regenerados, hash {drbg.sha256[:16]}…",
    ))
    votes = {str(k): v for k, v in sorted(result.votes_per_label.items())}
    checks.append(Check(
        "decisión recalculada = la publicada",
        votes == rec["votes_per_label"] and result.winning_label == rec["winning_label"],
        f"gana #{result.winning_label} con {result.winning_votes}/{result.num_samples} "
        f"(publicado: #{rec['winning_label']})",
    ))
    return checks
