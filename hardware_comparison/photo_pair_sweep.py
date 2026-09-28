"""Barrido de pares de fotos: reutiliza las semillas YA validadas por XEB en
las corridas de `run_comparison.py` (reconstruidas de forma determinista
a partir de los `counts` guardados en cada `metadata.json` — no hace
falta volver a tocar hardware real, `extract_xeb_validated_seed` es una
función pura de esos counts) y mide, sobre muchos pares de ataque
distintos, si la tasa de éxito de la defensa depende de qué semilla se
use (quantum vs. qiskit) — no solo de un par suelto como en
`run_comparison.py`.

Dos niveles de coste, a propósito:
- Voto mayoritario (300 muestras): barato, se corre sobre TODOS los
  pares — la parte que da la estadística agregada.
- CERTIFY formal (~24s cada uno): caro, solo sobre los primeros
  `N_CERTIFY_PAIRS` pares de la lista — para no disparar el tiempo total
  sin aportar mucho más.

Ejecutar: ./.venv/bin/python3 hardware_comparison/photo_pair_sweep.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import torch

from dp_smoothing.attack import pgd_targeted_attack
from dp_smoothing.dataset import load_all_faces, load_faces
from dp_smoothing.model import FaceIdentityClassifier
from dp_smoothing.smoothing import certify_radius, randomized_smoothing_predict
from dp_smoothing.train import evaluate_accuracy, train_classifier
from seed_management.drbg import HmacDrbg
from seed_management.extraction import extract_xeb_validated_seed

HERE = Path(__file__).resolve().parent
RUNS = ["output_08q_depth16", "output_12q_depth20"]

SIGMA = 0.045
VOTE_SAMPLES = 300
CERTIFY_N0 = 100
CERTIFY_N = 1000
CERTIFY_ALPHA = 0.001
N_CERTIFY_PAIRS = 3

NUM_PAIRS = 20
ATTACK_EPSILON = 0.02
RNG_SEED = 42


def reconstruct_seeds() -> dict[str, bytes]:
    """Reconstruye las 4 semillas validadas por XEB (2 corridas x quantum/
    qiskit) a partir de los `counts` guardados — determinista, mismo
    resultado exacto que la primera vez, sin tocar hardware."""
    seeds = {}
    for run in RUNS:
        meta = json.loads((HERE / run / "metadata.json").read_text())
        params = meta["circuit_params"]
        for branch in ("quantum_run", "qiskit_run"):
            info = meta[branch]
            seed = extract_xeb_validated_seed(
                counts=info["counts"],
                xeb_score=info["xeb_score"],
                num_qubits=params["num_qubits"],
                depth=params["depth"],
                backend_name=info["backend"],
                circuit_seed_source=meta["public_circuit_seed"]["source"],
            )
            # `seed.id` es un uuid4 fresco en cada llamada a
            # extract_xeb_validated_seed (por diseño — cada validación es
            # un evento propio), nunca va a coincidir con el guardado.
            # Lo que sí es determinista, y lo que hay que comprobar, es
            # el hash de los BITS (derivados de los counts vía SHA-512).
            reconstructed_hash = hashlib.sha256(seed.bits).hexdigest()
            assert reconstructed_hash == info["xeb_seed_sha256"], (
                f"Reconstrucción no coincide con la semilla original de {run}/{branch} "
                "— counts guardados no deterministas, revisar."
            )
            label = f"{run}__{'quantum' if branch == 'quantum_run' else 'qiskit'}"
            seeds[label] = seed.bits
    return seeds


def generate_pairs(num_pairs: int, num_identities: int = 40, samples_per_identity: int = 10):
    rng = np.random.default_rng(RNG_SEED)
    pairs, seen = [], set()
    while len(pairs) < num_pairs:
        source_id = int(rng.integers(0, num_identities))
        source_photo = int(rng.integers(0, samples_per_identity))
        target_id = int(rng.integers(0, num_identities))
        if target_id == source_id:
            continue
        key = (source_id, source_photo, target_id)
        if key in seen:
            continue
        seen.add(key)
        pairs.append(key)
    return pairs


def main() -> None:
    print("== Reconstruyendo las 4 semillas validadas por XEB (sin tocar hardware) ==")
    seeds = reconstruct_seeds()
    for label in seeds:
        print(f"  {label}: OK")

    print("\n== Entrenando el modelo (mismo procedimiento que ui/app.py) ==")
    X_train, X_test, y_train, y_test = load_faces()
    model = FaceIdentityClassifier()
    train_classifier(model, X_train, y_train, epochs=200, lr=1e-2)
    print(f"Precisión en test (limpio): {evaluate_accuracy(model, X_test, y_test):.1%}")

    all_images, all_labels = load_all_faces()
    pairs = generate_pairs(NUM_PAIRS)
    print(f"\n== {len(pairs)} pares de ataque generados (semilla RNG={RNG_SEED}) ==")

    results = {label: {"successes": 0, "total": 0, "per_pair": []} for label in seeds}
    certify_results: list[dict] = []

    t_start = time.perf_counter()
    for i, (source_id, source_photo, target_id) in enumerate(pairs):
        idx = source_id * 10 + source_photo
        clean_image = all_images[idx : idx + 1]

        with torch.no_grad():
            clean_pred = model(clean_image).argmax(dim=1).item()
        if clean_pred != source_id:
            print(f"  [{i}] id#{source_id} foto{source_photo}: ya mal clasificada en "
                  f"limpio (#{clean_pred}) — se salta este par.")
            continue

        attacked = pgd_targeted_attack(
            model, clean_image, target_label=target_id,
            epsilon=ATTACK_EPSILON, alpha=ATTACK_EPSILON / 10, steps=50,
        )
        with torch.no_grad():
            attacked_pred = model(attacked).argmax(dim=1).item()
        attack_l2 = torch.linalg.norm((attacked - clean_image).flatten(), ord=2).item()
        attack_ok = attacked_pred == target_id

        pair_line = (f"  [{i}] id#{source_id} foto{source_photo} -> obj#{target_id} "
                     f"(ataque {'OK' if attack_ok else 'FALLÓ'}, L2={attack_l2:.3f}): ")
        votes_this_pair = {}
        for label, seed_bits in seeds.items():
            drbg = HmacDrbg(entropy=seed_bits, personalization=f"sweep-{i}-{label}".encode())
            vote = randomized_smoothing_predict(
                model, attacked, drbg.generate, sigma=SIGMA,
                num_samples=VOTE_SAMPLES, num_examples=0,
            )
            success = vote.winning_label == source_id
            results[label]["total"] += 1
            results[label]["successes"] += int(success)
            results[label]["per_pair"].append({
                "pair_index": i, "success": success,
                "winning_label": vote.winning_label, "winning_votes": vote.winning_votes,
            })
            votes_this_pair[label] = f"{'✓' if success else '✗'}#{vote.winning_label}"
        print(pair_line + " | ".join(f"{k.split('__')[1][:2]}({k.split('__')[0][7:9]}q):{v}"
                                       for k, v in votes_this_pair.items()))

        if i < N_CERTIFY_PAIRS and attack_ok:
            for label, seed_bits in seeds.items():
                drbg = HmacDrbg(entropy=seed_bits, personalization=f"sweep-certify-{i}-{label}".encode())
                cert = certify_radius(
                    model, attacked, drbg.generate, sigma=SIGMA,
                    n0=CERTIFY_N0, n=CERTIFY_N, alpha=CERTIFY_ALPHA,
                )
                certify_results.append({
                    "pair_index": i, "seed": label, "abstained": cert.abstained,
                    "radius": cert.radius, "p_a_lower_bound": cert.p_a_lower_bound,
                    "covers_attack": (cert.radius >= attack_l2) if not cert.abstained else None,
                })
                print(f"      CERTIFY {label}: "
                      f"{'ABSTAIN' if cert.abstained else f'radio={cert.radius:.4f}'} "
                      f"(pA̅={cert.p_a_lower_bound:.3f})")

    elapsed = time.perf_counter() - t_start
    print(f"\n== Resumen ({elapsed:.0f}s) ==")
    summary = {}
    for label, r in results.items():
        rate = r["successes"] / r["total"] if r["total"] else 0.0
        summary[label] = {"successes": r["successes"], "total": r["total"], "rate": rate}
        print(f"  {label}: {r['successes']}/{r['total']} ({rate:.1%})")

    out = {
        "num_pairs_requested": NUM_PAIRS,
        "attack_epsilon": ATTACK_EPSILON,
        "sigma": SIGMA,
        "vote_samples": VOTE_SAMPLES,
        "rng_seed": RNG_SEED,
        "summary": summary,
        "per_pair_detail": {label: r["per_pair"] for label, r in results.items()},
        "certify_sample": certify_results,
    }
    (HERE / "photo_pair_sweep_results.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"\nResultados completos en {HERE / 'photo_pair_sweep_results.json'}")


if __name__ == "__main__":
    main()
