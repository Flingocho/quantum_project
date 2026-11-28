"""Ejemplos de ataque y defensa con semillas de hardware real (2026-11-28).

Consume semillas reales de la reserva (protocolo D23+D24) para atacar y
defender varias identidades exactamente como lo hace la demo con sus
valores por defecto, y audita cada semilla consumida.

Las parejas se fijan con una regla ANTES de ejecutar, para no elegir a
posteriori las que salen bien: foto de partida = primera foto de las
identidades de `SOURCES`; identidad objetivo del ataque = (origen + 13) mod
40. Se documentan todas, salgan como salgan.

Parámetros = los de la interfaz por defecto: ataque PGD dirigido con
epsilon 0,02, alpha epsilon/10, 50 pasos; defensa con sigma 0,045 y 200
copias. Modelo entrenado igual que en la interfaz (épocas 200, lr 1e-2),
con semilla de torch fija para que sea reproducible.

Ejecutar: ./.venv/bin/python3 demo_examples/run_examples.py
(consume len(SOURCES) semillas de la reserva real: es irreversible)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import torch  # noqa: E402

from dp_smoothing.attack import pgd_targeted_attack  # noqa: E402
from dp_smoothing.dataset import load_all_faces, load_faces  # noqa: E402
from dp_smoothing.model import FaceIdentityClassifier  # noqa: E402
from dp_smoothing.smoothing import randomized_smoothing_predict  # noqa: E402
from dp_smoothing.train import evaluate_accuracy, train_classifier  # noqa: E402
from seed_management.audit import audit_passed, verify_audit_record  # noqa: E402
from seed_management.drbg import HmacDrbg  # noqa: E402
from seed_management.store import SeedStore  # noqa: E402

OUT = Path(__file__).resolve().parent
SOURCES = [0, 4, 9, 14, 19, 24, 29, 34, 39]
TARGET_SHIFT = 13
EPSILON, STEPS = 0.02, 50
SIGMA, NUM_SAMPLES = 0.045, 200


def predict(model, image) -> int:
    model.eval()
    with torch.no_grad():
        return int(model(image).argmax(dim=1).item())


def main() -> None:
    torch.manual_seed(0)
    X_train, X_test, y_train, y_test = load_faces()
    model = FaceIdentityClassifier()
    train_classifier(model, X_train, y_train, epochs=200, lr=1e-2)
    test_acc = evaluate_accuracy(model, X_test, y_test)
    print(f"Modelo entrenado: precisión en test {test_acc:.4f}")

    images, labels = load_all_faces()
    store = SeedStore()
    available = sorted(
        (m for m in store.list_metadata()
         if not m["consumed"] and m.get("audit_record") and str(m["backend_name"]).startswith("ibm_")),
        key=lambda m: m["created_at"],
    )
    assert len(available) >= len(SOURCES), "no hay semillas suficientes"

    results = []
    images_out = []
    for source, meta in zip(SOURCES, available):
        target = (source + TARGET_SHIFT) % 40
        idx = source * 10
        image = images[idx: idx + 1]
        assert int(labels[idx]) == source
        clean_pred = predict(model, image)
        attacked = pgd_targeted_attack(model, image, target_label=target,
                                       epsilon=EPSILON, alpha=EPSILON / 10, steps=STEPS)
        attacked_pred = predict(model, attacked)

        bits = store.consume(meta["id"])
        smoothing = randomized_smoothing_predict(
            model, attacked, HmacDrbg(entropy=bits).generate,
            sigma=SIGMA, num_samples=NUM_SAMPLES, num_examples=1,
        )
        exported = store.export_audit(meta["id"])
        checks = verify_audit_record(exported["audit_record"], exported["seed_bits_hex"], online=True)
        passed = audit_passed(checks)

        attack_ok = attacked_pred == target
        if not attack_ok:
            outcome = "el ataque no engañó al modelo"
        elif smoothing.winning_label == source:
            outcome = "defensa exitosa"
        elif smoothing.winning_label == target:
            outcome = "el ataque sobrevive a la defensa"
        else:
            outcome = "la defensa no recupera la identidad (gana una tercera)"
        r = {
            "source_identity": source, "target_identity": target, "photo_index": idx,
            "clean_prediction": clean_pred, "attacked_prediction": attacked_pred,
            "attack_succeeded": attack_ok,
            "smoothing_winner": smoothing.winning_label,
            "smoothing_votes": f"{smoothing.winning_votes}/{smoothing.num_samples}",
            "votes_for_true": smoothing.votes_per_label.get(source, 0),
            "votes_for_target": smoothing.votes_per_label.get(target, 0),
            "outcome": outcome,
            "seed_id": meta["id"], "seed_xeb": meta["xeb_score"],
            "job_id": exported["audit_record"]["job_id"],
            "rekor_log_index": exported["audit_record"]["rekor_entry"]["log_index"],
            "audit_passed": passed,
            "audit_failed_checks": [c.name for c in checks if c.ok is False],
        }
        results.append(r)
        images_out.append((image, attacked, smoothing.example_noisy_images[0], r))
        print(f"#{source:2d} → #{target:2d}: limpia={clean_pred} atacada={attacked_pred} "
              f"defensa={smoothing.winning_label} ({r['smoothing_votes']}) · {outcome} · "
              f"semilla {meta['id'][:8]} auditoría {'OK' if passed else 'FALLA'}")

    summary = {
        "date": "2026-11-28", "model_test_accuracy": test_acc,
        "params": {"epsilon": EPSILON, "steps": STEPS, "sigma": SIGMA, "num_samples": NUM_SAMPLES,
                   "target_rule": f"(origen + {TARGET_SHIFT}) mod 40", "sources": SOURCES},
        "results": results,
    }
    (OUT / "results.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    torch.save([tuple(t.detach().clone() for t in (a, b, c)) for a, b, c, _ in images_out],
               OUT / "images.pt")
    print(f"\nResultados en {OUT / 'results.json'}")


if __name__ == "__main__":
    main()
