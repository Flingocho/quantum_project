"""Registro público de cada decisión de la defensa (D26): liga la semilla
auditada con el ruido que se usó de verdad al decidir.

El hueco que cierra: la auditoría de D23-D25 demuestra de dónde salió una
semilla, pero no que la defensa usara ESA semilla al clasificar una foto.
Un insider podría usar otro ruido (u otro modelo, o cambiar el resultado)
y enseñar después una semilla impecable.

Cada vez que la defensa consume una semilla en modo Real se registra, en
el momento de decidir:
- qué semilla (`seed_id` y su compromiso de D24),
- sobre qué foto (hash de la imagen de entrada exacta),
- con qué modelo (huella de todos sus pesos),
- con qué parámetros (sigma, número de copias),
- qué ruido (hash de los bytes exactos que generó el DRBG),
- qué decidió (votos por identidad y ganadora),
y ese registro se firma con la clave del proyecto y se publica en Rekor
(mismo mecanismo que D24). Después, con la semilla ya revelada, un
auditor regenera el ruido y recalcula la decisión
(`seed_pool/verify_inference.py`): si el ruido, el modelo o el resultado
no fueran los publicados, no cuadra.

Orden fijo de consumo: la defensa usa siempre la siguiente semilla en el
orden en que se generaron (`next_seed_in_order`). Así el operador no puede
escoger, entre las semillas de la reserva, la que deja pasar un ataque
concreto; el auditor comprueba que no se salta ninguna.

Lo que NO cierra: quien tenga la clave de la reserva puede leer la
siguiente semilla y pasársela a un atacante (con el orden fijo, además,
sabe cuál toca). Eso lo cubren el cifrado y la custodia de claves (un HSM
en producción), no la auditoría.

Privacidad: en producción la foto es un dato biométrico; se publicaría
solo su hash y la imagen se entregaría al auditor bajo acuerdo. En la
demo se guarda en el repo porque el dataset es público.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import torch

_ROOT = Path(__file__).resolve().parent.parent
INFERENCE_LOG_PATH = _ROOT / "seed_pool" / "inference_log.json"
MODELS_DIR = _ROOT / "seed_pool" / "inference_models"
INPUTS_DIR = _ROOT / "seed_pool" / "inference_inputs"
AUDITS_DIR = _ROOT / "seed_pool" / "auditorias"
GENERATION_LOG_PATH = _ROOT / "seed_pool" / "generation_log.json"

RECORD_VERSION = "D26-v1"


class HashingDrbg:
    """Envuelve `generate` de un DRBG y resume (SHA-256) todos los bytes
    que entrega, en orden. Es la huella del ruido exacto que se usó."""

    def __init__(self, generate):
        self._generate = generate
        self._hash = hashlib.sha256()
        self.num_bytes = 0

    def generate(self, n: int) -> bytes:
        out = self._generate(n)
        self._hash.update(out)
        self.num_bytes += len(out)
        return out

    @property
    def sha256(self) -> str:
        return self._hash.hexdigest()


def tensor_sha256(t: torch.Tensor) -> str:
    """Huella de un tensor: forma, tipo y bytes exactos."""
    a = t.detach().cpu().contiguous()
    h = hashlib.sha256(f"{a.dtype}|{tuple(a.shape)}|".encode())
    h.update(a.numpy().tobytes())
    return h.hexdigest()


def model_fingerprint(model: torch.nn.Module) -> str:
    """Huella de TODOS los pesos del modelo (extractor preentrenado y
    cabeza de clasificación), en orden de nombre."""
    h = hashlib.sha256()
    for name, value in sorted(model.state_dict().items()):
        h.update(name.encode())
        h.update(tensor_sha256(value).encode())
    return h.hexdigest()


def save_model_head(model, fingerprint: str, models_dir: Path | None = None) -> Path:
    """Guarda la cabeza de clasificación (lo único entrenado; el extractor
    es el preentrenado público `vggface2`). Idempotente."""
    models_dir = models_dir or MODELS_DIR
    models_dir.mkdir(parents=True, exist_ok=True)
    path = models_dir / f"{fingerprint[:16]}.pt"
    if not path.exists():
        torch.save({k: v.detach().clone() for k, v in model.classifier.state_dict().items()}, path)
    return path


def load_model(fingerprint: str, models_dir: Path | None = None):
    """Reconstruye el modelo de una inferencia: extractor preentrenado +
    la cabeza guardada."""
    from dp_smoothing.model import FaceIdentityClassifier

    models_dir = models_dir or MODELS_DIR
    model = FaceIdentityClassifier()
    model.classifier.load_state_dict(torch.load(models_dir / f"{fingerprint[:16]}.pt"))
    model.eval()
    return model


def save_input(image: torch.Tensor, inputs_dir: Path | None = None) -> tuple[str, Path]:
    inputs_dir = inputs_dir or INPUTS_DIR
    inputs_dir.mkdir(parents=True, exist_ok=True)
    sha = tensor_sha256(image)
    path = inputs_dir / f"{sha[:16]}.pt"
    if not path.exists():
        torch.save(image.detach().clone(), path)
    return sha, path


def generation_order(generation_log_path: Path | None = None) -> list[str]:
    """Semillas aceptadas con protocolo D24, en el orden en que se generaron."""
    log = json.loads((generation_log_path or GENERATION_LOG_PATH).read_text())
    return [
        e["seed_id"] for e in log
        if e.get("accepted") and e.get("seed_id")
        and str(e.get("protocol_version", "")).startswith("D24")
        and not e.get("later_invalidated")
    ]


def next_seed_in_order(store, generation_log_path: Path | None = None) -> dict | None:
    """La siguiente semilla a consumir: la primera, en orden de generación,
    que sigue sin consumir en la reserva. None si no queda ninguna."""
    available = {
        m["id"]: m for m in store.list_metadata()
        if not m["consumed"] and m.get("audit_record")
        and str(m.get("backend_name", "")).startswith("ibm_")
    }
    for seed_id in generation_order(generation_log_path):
        if seed_id in available:
            return available[seed_id]
    # Semillas válidas que no están en el registro de generación (p. ej. en
    # tests): la más antigua.
    if available:
        return min(available.values(), key=lambda m: m["created_at"])
    return None


def load_log(path: Path | None = None) -> list[dict]:
    path = path or INFERENCE_LOG_PATH
    return json.loads(path.read_text()) if path.exists() else []


def build_record(
    *,
    sequence: int,
    seed_id: str,
    seed_commitment_sha256: str,
    model_sha256: str,
    input_sha256: str,
    sigma: float,
    num_samples: int,
    noise_sha256: str,
    noise_num_bytes: int,
    votes_per_label: dict[int, int],
    winning_label: int,
    decided_at: str | None = None,
) -> dict:
    return {
        "version": RECORD_VERSION,
        "sequence": sequence,
        "seed_id": seed_id,
        "seed_commitment_sha256": seed_commitment_sha256,
        "model_sha256": model_sha256,
        "input_sha256": input_sha256,
        "sigma": sigma,
        "num_samples": num_samples,
        "noise_sha256": noise_sha256,
        "noise_num_bytes": noise_num_bytes,
        "votes_per_label": {str(k): v for k, v in sorted(votes_per_label.items())},
        "winning_label": winning_label,
        "decided_at": decided_at or datetime.now(timezone.utc).isoformat(),
    }


def record_digest(record: dict) -> str:
    return hashlib.sha256(
        json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def log_inference(
    record: dict,
    *,
    instance: str | None = "production",
    path: Path | None = None,
    publish=None,
) -> dict:
    """Publica el registro en Rekor y lo añade al registro local (solo se
    añade, nunca se reescribe). Si Rekor falla, se guarda igual, marcado
    como no publicado: nunca bloquea la defensa. `instance=None` no
    publica (tests)."""
    from .rekor_log import RekorError, publish_commitment

    publish = publish or publish_commitment
    path = path or INFERENCE_LOG_PATH
    digest = record_digest(record)
    entry = {"record": record, "record_sha256": digest, "rekor_entry": None, "publish_error": None}
    if instance is None:
        entry["publish_error"] = "publicación desactivada"
    else:
        try:
            entry["rekor_entry"] = publish(digest, instance).to_dict()
        except (RekorError, OSError) as exc:
            entry["publish_error"] = str(exc)
    log = load_log(path)
    log.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(log, indent=2, ensure_ascii=False))
    if instance == "production" and path == INFERENCE_LOG_PATH:
        # La decisión ya está en Rekor: publicar también el registro
        # (repo auditable-randomness-log), en segundo plano para no
        # retrasar la defensa.
        _publicar_registro(f"decisión {record.get('sequence')}")
    return entry


def _publicar_registro(motivo: str) -> None:
    import sys
    sys.path.insert(0, str(_ROOT / "seed_pool"))
    try:
        from publicar_registro import publicar_en_segundo_plano
        publicar_en_segundo_plano(motivo)
    except Exception as exc:  # noqa: BLE001 — nunca bloquea la defensa
        print(f"AVISO: registro no publicado ({exc}); a mano: seed_pool/publicar_registro.py")
