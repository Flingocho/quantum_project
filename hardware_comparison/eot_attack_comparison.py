"""Compara el ataque PGD no adaptativo (`dp_smoothing/attack.py`, el que
usa la demo en vivo) contra el ataque EOT-PGD adaptativo
(`dp_smoothing/eot_attack.py`, consciente de la defensa) — misma imagen,
mismo epsilon, misma semilla validada por XEB para la defensa.

No consume cuota de hardware real: reutiliza una de las semillas ya
validadas y guardadas en `hardware_comparison/output_08q_depth16/`,
reconstruida de forma determinista a partir de sus `counts` (mismo
mecanismo que `photo_pair_sweep.py`).

Pregunta que responde: el ataque de la demo nunca tuvo en cuenta la
defensa al optimizar (ver "Alcance real de la contribución" en
`docs/project.md`) — ¿sigue funcionando la defensa si el ataque SÍ la
tiene en cuenta?

Ejecutar: ./.venv/bin/python3 hardware_comparison/eot_attack_comparison.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import torch

from dp_smoothing.attack import pgd_targeted_attack
from dp_smoothing.dataset import load_all_faces, load_faces
from dp_smoothing.eot_attack import eot_pgd_targeted_attack
from dp_smoothing.model import FaceIdentityClassifier
from dp_smoothing.smoothing import certify_radius, randomized_smoothing_predict
from dp_smoothing.train import evaluate_accuracy, train_classifier
from seed_management.drbg import HmacDrbg
from seed_management.extraction import extract_xeb_validated_seed

HERE = Path(__file__).resolve().parent
RUN = "output_08q_depth16"  # la corrida conservadora, XEB=0.928

SIGMA = 0.045
VOTE_SAMPLES = 300
CERTIFY_N0 = 100
CERTIFY_N = 1000
CERTIFY_ALPHA = 0.001

# Mismo par que en run_comparison.py / photo_pair_sweep.py, para
# comparabilidad directa con los resultados ya documentados.
SOURCE_IDENTITY = 0
SOURCE_PHOTO = 1
TARGET_IDENTITY = 5
EPSILON = 0.02
EOT_SAMPLES_PER_STEP = 16


def reconstruct_quantum_seed() -> bytes:
    meta = json.loads((HERE / RUN / "metadata.json").read_text())
    params = meta["circuit_params"]
    info = meta["quantum_run"]
    seed = extract_xeb_validated_seed(
        counts=info["counts"], xeb_score=info["xeb_score"],
        num_qubits=params["num_qubits"], depth=params["depth"],
        backend_name=info["backend"],
        circuit_seed_source=meta["public_circuit_seed"]["source"],
    )
    assert hashlib.sha256(seed.bits).hexdigest() == info["xeb_seed_sha256"], (
        "Reconstrucción no coincide — counts guardados no deterministas, revisar."
    )
    return seed.bits


def defend(label: str, seed_bits: bytes, model, attacked_image, attack_l2) -> None:
    drbg_vote = HmacDrbg(entropy=seed_bits, personalization=f"eot-cmp-{label}-vote".encode())
    vote = randomized_smoothing_predict(
        model, attacked_image, drbg_vote.generate,
        sigma=SIGMA, num_samples=VOTE_SAMPLES, num_examples=0,
    )
    success = vote.winning_label == SOURCE_IDENTITY
    print(f"  Voto ({VOTE_SAMPLES} muestras): clase #{vote.winning_label} "
          f"({'CORRECTA' if success else 'incorrecta'}, {vote.winning_votes}/{vote.num_samples}) "
          f"— {vote.votes_per_label}")

    drbg_certify = HmacDrbg(entropy=seed_bits, personalization=f"eot-cmp-{label}-certify".encode())
    t0 = time.perf_counter()
    cert = certify_radius(
        model, attacked_image, drbg_certify.generate,
        sigma=SIGMA, n0=CERTIFY_N0, n=CERTIFY_N, alpha=CERTIFY_ALPHA,
    )
    elapsed = time.perf_counter() - t0
    if cert.abstained:
        print(f"  CERTIFY: ABSTAIN (pA̅={cert.p_a_lower_bound:.3f}) en {elapsed:.1f}s")
    else:
        covered = cert.radius >= attack_l2
        print(f"  CERTIFY: clase #{cert.predicted_label}, radio={cert.radius:.4f} "
              f"({'CUBRE' if covered else 'NO cubre'} L2={attack_l2:.4f}) en {elapsed:.1f}s")


def main() -> None:
    print("== Reconstruyendo semilla validada por XEB (sin tocar hardware) ==")
    seed_bits = reconstruct_quantum_seed()
    print("  OK\n")

    print("== Entrenando el modelo ==")
    X_train, X_test, y_train, y_test = load_faces()
    model = FaceIdentityClassifier()
    train_classifier(model, X_train, y_train, epochs=200, lr=1e-2)
    print(f"Precisión en test (limpio): {evaluate_accuracy(model, X_test, y_test):.1%}\n")

    all_images, _ = load_all_faces()
    idx = SOURCE_IDENTITY * 10 + SOURCE_PHOTO
    clean_image = all_images[idx:idx + 1]

    print(f"== Ataque 1/2: PGD no adaptativo (attack.py, el que usa la demo) ==")
    t0 = time.perf_counter()
    attacked_naive = pgd_targeted_attack(
        model, clean_image, target_label=TARGET_IDENTITY,
        epsilon=EPSILON, alpha=EPSILON / 10, steps=50,
    )
    t_naive = time.perf_counter() - t0
    with torch.no_grad():
        pred_naive = model(attacked_naive).argmax(dim=1).item()
    l2_naive = torch.linalg.norm((attacked_naive - clean_image).flatten(), ord=2).item()
    print(f"Predicción atacada: clase #{pred_naive}, L2={l2_naive:.4f} ({t_naive:.1f}s)")
    defend("naive", seed_bits, model, attacked_naive, l2_naive)

    print(f"\n== Ataque 2/2: EOT-PGD adaptativo (eot_attack.py, conoce sigma={SIGMA}) ==")
    t0 = time.perf_counter()
    attacked_eot = eot_pgd_targeted_attack(
        model, clean_image, target_label=TARGET_IDENTITY, sigma=SIGMA,
        epsilon=EPSILON, alpha=EPSILON / 10, steps=50,
        samples_per_step=EOT_SAMPLES_PER_STEP,
    )
    t_eot = time.perf_counter() - t0
    with torch.no_grad():
        pred_eot = model(attacked_eot).argmax(dim=1).item()
    l2_eot = torch.linalg.norm((attacked_eot - clean_image).flatten(), ord=2).item()
    print(f"Predicción atacada: clase #{pred_eot}, L2={l2_eot:.4f} ({t_eot:.1f}s)")
    defend("eot", seed_bits, model, attacked_eot, l2_eot)

    result = {
        "source_identity": SOURCE_IDENTITY, "target_identity": TARGET_IDENTITY,
        "epsilon": EPSILON, "sigma": SIGMA,
        "naive_attack": {"predicted": pred_naive, "l2": l2_naive, "elapsed_s": t_naive},
        "eot_attack": {"predicted": pred_eot, "l2": l2_eot, "elapsed_s": t_eot,
                        "samples_per_step": EOT_SAMPLES_PER_STEP},
    }
    (HERE / "eot_attack_comparison_result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False)
    )
    print(f"\nResultado guardado en {HERE / 'eot_attack_comparison_result.json'}")


if __name__ == "__main__":
    main()
