"""Tests del modelo base de reconocimiento facial (dp_smoothing).

Usan un subconjunto pequeño del dataset y pocas épocas — el objetivo es
verificar que el pipeline es correcto (formas, gradientes, que la loss
baja), no reproducir la precisión completa (eso ya se verificó
manualmente: 99.17% en test — ver el registro interno de sesiones).
"""

from unittest.mock import patch

import numpy as np
import pytest
import torch
from scipy.stats import norm

from dp_smoothing.attack import pgd_targeted_attack
from dp_smoothing.dataset import IMAGE_SIZE, load_faces, preprocess_for_embedding
from dp_smoothing.model import EMBEDDING_DIM, FaceIdentityClassifier
from dp_smoothing.smoothing import (
    SmoothingResult,
    _clopper_pearson_lower_bound,
    bytes_to_gaussian_noise,
    certify_radius,
    randomized_smoothing_predict,
)
from dp_smoothing.train import evaluate_accuracy, train_classifier
from seed_management.drbg import HmacDrbg


@pytest.fixture(scope="module")
def small_data():
    X_train, X_test, y_train, y_test = load_faces(test_size=0.3, random_state=0)
    # Subconjunto pequeño (2 clases) para que los tests no tarden minutos.
    mask_train = y_train < 2
    mask_test = y_test < 2
    return X_train[mask_train], X_test[mask_test], y_train[mask_train], y_test[mask_test]


@pytest.fixture(scope="module")
def model():
    return FaceIdentityClassifier(num_identities=40)


@pytest.fixture(scope="module")
def trained_model(small_data):
    # Entrenado de verdad (no solo inicializado) para que el ataque PGD
    # tenga un modelo realista sobre el que actuar.
    X_train, _, y_train, _ = small_data
    m = FaceIdentityClassifier(num_identities=40)
    train_classifier(m, X_train, y_train, epochs=100, lr=1e-2)
    return m


def test_load_faces_shapes():
    X_train, X_test, y_train, y_test = load_faces()
    assert X_train.shape[1:] == (1, 64, 64)
    assert X_train.dtype == torch.float32
    assert X_train.min() >= 0.0 and X_train.max() <= 1.0
    assert len(X_train) + len(X_test) == 400
    assert set(y_train.tolist()) | set(y_test.tolist()) == set(range(40))


def test_preprocess_for_embedding_shape_and_range():
    images = torch.rand(3, 1, 64, 64)
    out = preprocess_for_embedding(images)
    assert out.shape == (3, 3, IMAGE_SIZE, IMAGE_SIZE)
    assert out.min() >= -1.0 and out.max() <= 1.0


def test_embedder_parameters_are_frozen(model):
    assert all(not p.requires_grad for p in model.embedder.parameters())
    assert all(p.requires_grad for p in model.classifier.parameters())


def test_forward_output_shape(model, small_data):
    X_train, _, _, _ = small_data
    logits = model(X_train)
    assert logits.shape == (len(X_train), 40)


def test_gradient_flows_to_input_image(model, small_data):
    # Crítico para el ataque PGD (más adelante): el pipeline completo
    # debe ser diferenciable respecto a la imagen de entrada, no solo
    # respecto a los pesos de la cabeza de clasificación.
    X_train, _, y_train, _ = small_data
    image = X_train[:1].clone().requires_grad_(True)
    logits = model(image)
    loss = torch.nn.functional.cross_entropy(logits, y_train[:1])
    loss.backward()
    assert image.grad is not None
    assert torch.any(image.grad != 0)


def test_train_classifier_reduces_loss(small_data):
    X_train, _, y_train, _ = small_data
    local_model = FaceIdentityClassifier(num_identities=40)
    losses = train_classifier(local_model, X_train, y_train, epochs=10, lr=1e-2)
    assert len(losses) == 10
    assert losses[-1] < losses[0]


def test_evaluate_accuracy_range(model, small_data):
    X_train, _, y_train, _ = small_data
    acc = evaluate_accuracy(model, X_train, y_train)
    assert 0.0 <= acc <= 1.0


def test_pgd_attack_changes_prediction_to_target(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    true_label = y_train[0].item()
    target_label = 1 - true_label  # la otra de las 2 clases del subset

    attacked = pgd_targeted_attack(
        trained_model, image, target_label=target_label, epsilon=0.2, alpha=0.02, steps=50
    )
    with torch.no_grad():
        pred = trained_model(attacked).argmax(dim=1).item()
    assert pred == target_label


def test_pgd_attack_perturbation_bounded_by_epsilon(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()
    epsilon = 0.1

    attacked = pgd_targeted_attack(
        trained_model, image, target_label=target_label, epsilon=epsilon, alpha=0.01, steps=20
    )
    diff = (attacked - image).abs()
    assert diff.max().item() <= epsilon + 1e-6


def test_pgd_attack_output_stays_valid_image_range(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()

    attacked = pgd_targeted_attack(
        trained_model, image, target_label=target_label, epsilon=0.3, alpha=0.02, steps=20
    )
    assert attacked.min() >= 0.0
    assert attacked.max() <= 1.0
    assert attacked.shape == image.shape


def test_pgd_attack_does_not_modify_model_weights(trained_model, small_data):
    X_train, _, y_train, _ = small_data
    image = X_train[:1]
    target_label = 1 - y_train[0].item()
    weights_before = trained_model.classifier.weight.clone()

    pgd_targeted_attack(trained_model, image, target_label=target_label, steps=10)

    assert torch.equal(weights_before, trained_model.classifier.weight)


# ---------------------------------------------------------------------
# smoothing.py
# ---------------------------------------------------------------------


def test_bytes_to_gaussian_noise_shape_and_statistics():
    rng = np.random.default_rng(0)
    random_bytes = rng.bytes(64 * 64 * 8)
    noise = bytes_to_gaussian_noise(random_bytes, (64, 64), sigma=0.25)

    assert noise.shape == (64, 64)
    assert abs(noise.mean()) < 0.02  # esperado ~0
    assert abs(noise.std() - 0.25) < 0.02  # esperado ~sigma


def test_bytes_to_gaussian_noise_raises_if_not_enough_bytes():
    with pytest.raises(ValueError):
        bytes_to_gaussian_noise(b"too short", (64, 64), sigma=0.1)


def _make_drbg() -> HmacDrbg:
    return HmacDrbg(entropy=b"\x42" * 64)


def test_randomized_smoothing_votes_sum_to_num_samples(trained_model, small_data):
    X_train, _, _, _ = small_data
    image = X_train[:1]
    drbg = _make_drbg()

    result = randomized_smoothing_predict(
        trained_model, image, drbg.generate, sigma=0.02, num_samples=20
    )
    assert sum(result.votes_per_label.values()) == 20
    assert result.votes_per_label[result.winning_label] == result.winning_votes
    assert result.winning_votes == max(result.votes_per_label.values())


def test_randomized_smoothing_is_deterministic_given_same_drbg_state(trained_model, small_data):
    X_train, _, _, _ = small_data
    image = X_train[:1]

    result_a = randomized_smoothing_predict(
        trained_model, image, _make_drbg().generate, sigma=0.02, num_samples=20
    )
    result_b = randomized_smoothing_predict(
        trained_model, image, _make_drbg().generate, sigma=0.02, num_samples=20
    )
    assert result_a.votes_per_label == result_b.votes_per_label


def test_randomized_smoothing_returns_requested_examples(trained_model, small_data):
    X_train, _, _, _ = small_data
    image = X_train[:1]
    drbg = _make_drbg()

    result = randomized_smoothing_predict(
        trained_model, image, drbg.generate, sigma=0.02, num_samples=10, num_examples=3
    )
    assert len(result.example_noisy_images) == 3
    assert all(ex.shape == image.shape for ex in result.example_noisy_images)


# ---------------------------------------------------------------------
# smoothing.py — certify_radius (Cohen et al., CERTIFY)
# ---------------------------------------------------------------------


def test_clopper_pearson_lower_bound_zero_successes_is_zero():
    assert _clopper_pearson_lower_bound(0, 100, alpha=0.001) == 0.0


def test_clopper_pearson_lower_bound_increases_with_successes():
    trials = 1000
    bounds = [_clopper_pearson_lower_bound(k, trials, alpha=0.001) for k in [500, 700, 900, 1000]]
    assert bounds == sorted(bounds)
    assert all(0.0 <= b <= 1.0 for b in bounds)


def test_clopper_pearson_lower_bound_is_pessimistic_vs_empirical_proportion():
    # La cota (1 - alpha) siempre queda por debajo del cociente empírico
    # k/n, salvo en los extremos 0 y n — es el precio de la garantía
    # estadística, no un error de cálculo.
    k, n = 700, 1000
    bound = _clopper_pearson_lower_bound(k, n, alpha=0.001)
    assert bound < k / n


def test_certify_radius_non_abstained_radius_matches_formula():
    fake_result = SmoothingResult(3, 950, 1000, {3: 950, 7: 50}, [])
    with patch(
        "dp_smoothing.smoothing.randomized_smoothing_predict",
        side_effect=[fake_result, fake_result],
    ):
        result = certify_radius(
            model=None, image=None, drbg_generate=None, sigma=0.045, n0=100, n=1000, alpha=0.001
        )
    assert not result.abstained
    assert result.predicted_label == 3
    assert result.p_a_lower_bound > 0.5
    assert result.radius == pytest.approx(0.045 * norm.ppf(result.p_a_lower_bound))


def test_certify_radius_abstains_when_no_majority_survives_the_bound():
    selection = SmoothingResult(3, 30, 100, {3: 30, 7: 28, 9: 42}, [])
    estimation = SmoothingResult(9, 480, 1000, {3: 480, 7: 300, 9: 220}, [])
    with patch(
        "dp_smoothing.smoothing.randomized_smoothing_predict",
        side_effect=[selection, estimation],
    ):
        result = certify_radius(
            model=None, image=None, drbg_generate=None, sigma=0.045, n0=100, n=1000, alpha=0.001
        )
    assert result.abstained
    assert result.radius == 0.0
    assert result.p_a_lower_bound <= 0.5


def test_certify_radius_uses_selection_class_from_n0_round_for_estimation():
    # cAHat se fija con la tanda de selección (n0); la tanda de estimación
    # (n) debe contar los votos de ESA clase, aunque otra clase reciba más
    # votos en esa segunda tanda — si no, se estaría "haciendo trampa"
    # (reutilizar la misma tanda para elegir y para certificar infla la
    # confianza real). Ver Cohen et al. 2019, sección 3.2.
    selection = SmoothingResult(3, 60, 100, {3: 60, 7: 40}, [])
    estimation = SmoothingResult(7, 600, 1000, {3: 400, 7: 600}, [])
    with patch(
        "dp_smoothing.smoothing.randomized_smoothing_predict",
        side_effect=[selection, estimation],
    ):
        result = certify_radius(
            model=None, image=None, drbg_generate=None, sigma=0.045, n0=100, n=1000, alpha=0.001
        )
    assert result.predicted_label == 3
    assert result.n_a == 400


def test_certify_radius_end_to_end_runs_and_reports_consistent_fields(trained_model, small_data):
    X_train, _, _, _ = small_data
    image = X_train[:1]
    drbg = _make_drbg()

    result = certify_radius(trained_model, image, drbg.generate, sigma=0.02, n0=5, n=20, alpha=0.05)
    assert result.n0 == 5
    assert result.n == 20
    assert result.alpha == 0.05
    assert 0.0 <= result.p_a_lower_bound <= 1.0
    if result.abstained:
        assert result.radius == 0.0
    else:
        assert result.radius > 0.0
