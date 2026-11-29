"""Precalcula el caso de identidades de la presentación (`ui/pitch_app.py`).

No inventa nada: reconstruye la decisión real #2 del registro (Alice, #34, atacada para
pasar por Bob, #36) (D26), la
que está publicada en el Rekor de producción y que la presentación audita
en directo. Del registro salen el modelo, la foto atacada y la semilla
(ya consumida y publicada en `seed_pool/auditorias/`); con la semilla se
regenera exactamente el mismo ruido, y el script comprueba que su hash y
los votos coinciden con lo registrado antes de guardar nada.

    ./.venv/bin/python3 pitch_demo/precompute.py

Salida en `pitch_demo/precomputed/`: PNGs y `case.json`.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402

from dp_smoothing.dataset import load_all_faces  # noqa: E402
from dp_smoothing.smoothing import randomized_smoothing_predict  # noqa: E402
from seed_management import inference_log as il  # noqa: E402
from seed_management.drbg import HmacDrbg  # noqa: E402

OUT = ROOT / "pitch_demo" / "precomputed"
SOURCE, TARGET = 34, 36
DECISION = 2  # decisión real registrada que se reconstruye
NAMES = {SOURCE: "Alice", TARGET: "Bob"}  # nombres ficticios para la presentación
NUM_THUMBS = 12


def _png(arr: np.ndarray, size: int) -> bytes:
    img = Image.fromarray(arr)
    img = img.resize((size, size), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def face_png(t: torch.Tensor, size: int = 384) -> bytes:
    arr = (t[0, 0].detach().numpy() * 255).clip(0, 255).astype(np.uint8)
    return _png(arr, size)


def diff_png(before: torch.Tensor, after: torch.Tensor, size: int = 384) -> bytes:
    """Patrón de ruido del ataque, en blanco y negro: gris medio = sin
    cambio, blanco = píxel aclarado, negro = oscurecido (amplificado)."""
    diff = (after - before)[0, 0].detach().numpy()
    peak = np.abs(diff).max() or 1.0
    arr = ((diff / peak) * 127 + 128).clip(0, 255).astype(np.uint8)
    return _png(arr, size)


def main() -> int:
    entry = next(e for e in il.load_log() if e["record"]["sequence"] == DECISION)
    rec = entry["record"]
    seed = json.loads((il.AUDITS_DIR / f"{rec['seed_id']}.json").read_text())

    model = il.load_model(rec["model_sha256"])
    attacked = torch.load(il.INPUTS_DIR / f"{rec['input_sha256'][:16]}.pt")
    assert il.tensor_sha256(attacked) == rec["input_sha256"], "la foto no es la registrada"
    images, _ = load_all_faces()
    original = images[SOURCE * 10: SOURCE * 10 + 1]

    with torch.no_grad():
        p_clean = torch.softmax(model(original), dim=1)[0]
        p_att = torch.softmax(model(attacked), dim=1)[0]
    clean_pred, att_pred = int(p_clean.argmax()), int(p_att.argmax())
    assert (clean_pred, att_pred) == (SOURCE, TARGET), (clean_pred, att_pred)

    drbg = il.HashingDrbg(HmacDrbg(entropy=bytes.fromhex(seed["seed_bits_hex"])).generate)
    result = randomized_smoothing_predict(model, attacked, drbg.generate, sigma=rec["sigma"],
                                          num_samples=rec["num_samples"], num_examples=NUM_THUMBS)
    assert drbg.sha256 == rec["noise_sha256"], "el ruido regenerado no coincide con el registrado"
    votes = {str(k): v for k, v in result.votes_per_label.items()}
    assert votes == rec["votes_per_label"], (votes, rec["votes_per_label"])

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "original.png").write_bytes(face_png(original))
    (OUT / "attacked.png").write_bytes(face_png(attacked))
    (OUT / "diff.png").write_bytes(diff_png(original, attacked))
    # Bob: la persona por la que el ataque hace pasar a Alice.
    (OUT / "target.png").write_bytes(face_png(images[TARGET * 10: TARGET * 10 + 1]))
    for i, img in enumerate(result.example_noisy_images):
        (OUT / f"noisy_{i:02d}.png").write_bytes(face_png(img, 160))

    # Un trozo de 6x6 píxeles (zona del ojo) para enseñar que la IA ve números.
    r0, c0 = 24, 18
    patch = lambda t: [[round(float(v), 2) for v in row] for row in t[0, 0, r0:r0 + 6, c0:c0 + 6]]  # noqa: E731

    case = {
        "source": SOURCE, "target": TARGET, "names": {str(k): v for k, v in NAMES.items()},
        "clean_pred": clean_pred, "clean_conf": round(float(p_clean[clean_pred]), 4),
        "attacked_pred": att_pred, "attacked_conf": round(float(p_att[att_pred]), 4),
        "max_pixel_change": round(float((attacked - original).abs().max()), 4),
        "patch_origin": [r0, c0], "patch_original": patch(original), "patch_attacked": patch(attacked),
        "votes": votes, "num_samples": rec["num_samples"], "sigma": rec["sigma"],
        "winning_label": rec["winning_label"], "num_thumbs": len(result.example_noisy_images),
        "decision": {"sequence": rec["sequence"], "decided_at": rec["decided_at"],
                     "rekor_log_index": entry["rekor_entry"]["log_index"],
                     "record_sha256": entry["record_sha256"]},
        "seed": {"id": rec["seed_id"], "backend": seed["audit_record"]["backend_name"],
                 "xeb": seed["xeb_score"], "job_id": seed["audit_record"]["job_id"],
                 "rekor_log_index": seed["audit_record"]["rekor_entry"]["log_index"]},
    }
    (OUT / "case.json").write_text(json.dumps(case, indent=2, ensure_ascii=False))
    print(f"ok: #{SOURCE} -> #{att_pred} ({case['attacked_conf']:.0%}), defensa {votes}, ruido verificado")
    return 0


if __name__ == "__main__":
    sys.exit(main())
