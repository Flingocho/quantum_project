"""Tests del ataque adaptativo EOT-PGD (dp_smoothing/eot_attack.py).

Mismo patrón que los tests de `pgd_targeted_attack` en
test_dp_smoothing.py — reutiliza sus fixtures (`trained_model`,
`small_data`) importándolas del mismo módulo en vez de duplicarlas.
"""

from __future__ import annotations

import torch

from dp_smoothing.eot_attack import eot_pgd_targeted_attack
from tests.test_dp_smoothing import small_data, trained_model  # noqa: F401 (fixtures)


def test_eot_attack_perturbation_bounded_by_epsilon(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()
    epsilon = 0.1

    torch.manual_seed(0)
    attacked = eot_pgd_targeted_attack(
        trained_model, image, target_label=target_label, sigma=0.02,
        epsilon=epsilon, alpha=0.01, steps=10, samples_per_step=4,
    )
    diff = (attacked - image).abs()
    assert diff.max().item() <= epsilon + 1e-6


def test_eot_attack_output_stays_valid_image_range(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()

    torch.manual_seed(0)
    attacked = eot_pgd_targeted_attack(
        trained_model, image, target_label=target_label, sigma=0.02,
        epsilon=0.15, alpha=0.02, steps=10, samples_per_step=4,
    )
    assert attacked.min() >= 0.0
    assert attacked.max() <= 1.0
    assert attacked.shape == image.shape


def test_eot_attack_does_not_modify_model_weights(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()
    weights_before = trained_model.classifier.weight.clone()

    torch.manual_seed(0)
    eot_pgd_targeted_attack(
        trained_model, image, target_label=target_label, sigma=0.02, steps=5, samples_per_step=4
    )

    assert torch.equal(weights_before, trained_model.classifier.weight)


def test_eot_attack_gradient_flows_to_input_with_batch_of_noisy_copies(trained_model, small_data):
    # Caso de regresión análogo al de pgd_targeted_attack con batch_size=1
    # (ver "Hallazgo de implementación" en docs/modules/dp_smoothing.md): aquí
    # el batch interno de copias ruidosas (`samples_per_step`) pasa por
    # el extractor congelado en modo eval — confirma que no revienta con
    # BatchNorm igual que el ataque no adaptativo.
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()

    torch.manual_seed(0)
    attacked = eot_pgd_targeted_attack(
        trained_model, image, target_label=target_label, sigma=0.02,
        steps=3, samples_per_step=1,  # el caso límite: una sola copia ruidosa por paso
    )
    assert attacked.shape == image.shape


def test_eot_attack_differs_from_clean_image(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()

    torch.manual_seed(0)
    attacked = eot_pgd_targeted_attack(
        trained_model, image, target_label=target_label, sigma=0.02,
        epsilon=0.1, alpha=0.01, steps=10, samples_per_step=4,
    )
    assert not torch.equal(attacked, image)
