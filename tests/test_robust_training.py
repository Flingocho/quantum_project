"""Tests de `robust_training.py`: fine-tuning parcial del extractor
(`unfreeze_tail=True`) con ruido Gaussiano. Usan subconjuntos pequeños
del dataset (2-3 identidades, pocas épocas) — el objetivo es verificar
que el mecanismo es correcto (qué parámetros reciben gradiente, que los
dos grupos de LR se aplican, que la loss baja), no medir precisión real
(eso se mide en el barrido de `docs/modules/dp_smoothing.md`).
"""

import pytest
import torch

from dp_smoothing.dataset import load_faces
from dp_smoothing.model import FaceIdentityClassifier
from dp_smoothing.robust_training import _augment_batch, train_robust_classifier
from dp_smoothing.train import evaluate_accuracy


@pytest.fixture(scope="module")
def small_data():
    X_train, X_test, y_train, y_test = load_faces(test_size=0.3, random_state=0)
    mask_train = y_train < 3
    mask_test = y_test < 3
    return X_train[mask_train], X_test[mask_test], y_train[mask_train], y_test[mask_test]


def test_unfreeze_tail_false_keeps_default_behavior():
    model = FaceIdentityClassifier(num_identities=40)
    assert all(not p.requires_grad for p in model.embedder.parameters())
    assert all(p.requires_grad for p in model.classifier.parameters())


def test_unfreeze_tail_true_only_unfreezes_the_expected_tail():
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)

    assert all(p.requires_grad for p in model.embedder.block8.parameters())
    assert all(p.requires_grad for p in model.embedder.last_linear.parameters())
    assert all(p.requires_grad for p in model.embedder.last_bn.parameters())
    assert all(p.requires_grad for p in model.classifier.parameters())

    unfrozen_ids = {
        id(p)
        for p in (
            list(model.embedder.block8.parameters())
            + list(model.embedder.last_linear.parameters())
            + list(model.embedder.last_bn.parameters())
        )
    }
    for name, param in model.embedder.named_parameters():
        if id(param) not in unfrozen_ids:
            assert not param.requires_grad, f"{name} debería seguir congelado"


def test_train_robust_classifier_reduces_train_loss(small_data):
    X_train, _, y_train, _ = small_data
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)

    history = train_robust_classifier(
        model, X_train, y_train, sigma=0.05, epochs=15, lr_head=1e-2, lr_extractor=1e-3
    )
    assert len(history["train_losses"]) == 15
    assert history["train_losses"][-1] < history["train_losses"][0]


def test_train_robust_classifier_tracks_val_accuracy_history(small_data):
    X_train, X_test, y_train, y_test = small_data
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)

    history = train_robust_classifier(
        model,
        X_train,
        y_train,
        sigma=0.05,
        epochs=5,
        val_images=X_test,
        val_labels=y_test,
    )
    assert len(history["val_accuracies"]) == 5
    assert all(0.0 <= acc <= 1.0 for acc in history["val_accuracies"])
    assert 0 <= history["best_val_epoch"] < 5


def test_train_robust_classifier_restores_best_val_checkpoint(small_data):
    # El modelo devuelto debe quedar en el estado de su mejor época de
    # validación, no en el de la última — verificado forzando manchas de
    # sobreajuste con muchas épocas sobre muy pocos datos.
    X_train, X_test, y_train, y_test = small_data
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)

    history = train_robust_classifier(
        model,
        X_train,
        y_train,
        sigma=0.05,
        epochs=30,
        val_images=X_test,
        val_labels=y_test,
    )
    model.eval()
    restored_acc = evaluate_accuracy(model, X_test, y_test)
    assert restored_acc == pytest.approx(history["val_accuracies"][history["best_val_epoch"]])


def test_train_robust_classifier_without_val_data_has_no_best_epoch(small_data):
    X_train, _, y_train, _ = small_data
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)

    history = train_robust_classifier(model, X_train, y_train, sigma=0.05, epochs=3)
    assert history["val_accuracies"] == []
    assert history["best_val_epoch"] == -1


def test_train_robust_classifier_uses_two_param_groups_with_different_lr(small_data):
    X_train, _, y_train, _ = small_data
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)

    captured = {}
    original_adam = torch.optim.Adam

    def spy_adam(param_groups, **kwargs):
        captured["param_groups"] = param_groups
        return original_adam(param_groups, **kwargs)

    torch.optim.Adam = spy_adam
    try:
        train_robust_classifier(
            model, X_train, y_train, sigma=0.05, epochs=1, lr_head=1e-2, lr_extractor=1e-3
        )
    finally:
        torch.optim.Adam = original_adam

    groups = captured["param_groups"]
    assert len(groups) == 2
    lrs = {g["lr"] for g in groups}
    assert lrs == {1e-2, 1e-3}


def test_train_robust_classifier_moves_tensors_to_requested_device(small_data):
    X_train, _, y_train, _ = small_data
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)

    train_robust_classifier(
        model, X_train, y_train, sigma=0.05, epochs=1, device="cpu"
    )
    assert next(model.parameters()).device.type == "cpu"


def test_unfreeze_full_unfreezes_the_whole_embedder():
    model = FaceIdentityClassifier(num_identities=40, unfreeze_full=True)
    assert all(p.requires_grad for p in model.embedder.parameters())
    assert all(p.requires_grad for p in model.classifier.parameters())


def test_unfreeze_full_takes_priority_over_unfreeze_tail():
    model = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True, unfreeze_full=True)
    assert all(p.requires_grad for p in model.embedder.parameters())


def test_augment_batch_is_identity_by_default(small_data):
    X_train, _, y_train, _ = small_data
    images, labels = _augment_batch(X_train, y_train, copies=1, geometric=False)
    assert images is X_train
    assert labels is y_train


def test_augment_batch_repeats_without_geometric_transform(small_data):
    X_train, _, y_train, _ = small_data
    images, labels = _augment_batch(X_train, y_train, copies=3, geometric=False)
    assert images.shape[0] == 3 * X_train.shape[0]
    assert labels.shape[0] == 3 * y_train.shape[0]
    assert torch.equal(images[: len(X_train)], X_train)


def test_augment_batch_with_geometric_transform_changes_pixels(small_data):
    X_train, _, y_train, _ = small_data
    images, labels = _augment_batch(X_train, y_train, copies=2, geometric=True)
    assert images.shape[0] == 2 * X_train.shape[0]
    assert images.min() >= 0.0 and images.max() <= 1.0
    # Con rotación/traslación/brillo aleatorios, extremadamente
    # improbable que alguna copia salga pixel a pixel igual al original.
    assert not torch.equal(images[: len(X_train)], X_train)


def test_train_robust_classifier_micro_batch_matches_full_batch(small_data):
    # La acumulación de gradiente por micro-batches debe reproducir el
    # mismo resultado matemático que un único paso sobre el batch
    # completo (mismo modelo inicial, mismo ruido — fijamos la semilla
    # antes de cada llamada para que el ruido Gaussiano de la época sea
    # idéntico en ambos casos).
    X_train, _, y_train, _ = small_data

    torch.manual_seed(0)
    model_full = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)
    torch.manual_seed(123)
    train_robust_classifier(model_full, X_train, y_train, sigma=0.05, epochs=1, micro_batch_size=None)

    torch.manual_seed(0)
    model_chunked = FaceIdentityClassifier(num_identities=40, unfreeze_tail=True)
    torch.manual_seed(123)
    train_robust_classifier(model_chunked, X_train, y_train, sigma=0.05, epochs=1, micro_batch_size=7)

    for p_full, p_chunked in zip(model_full.parameters(), model_chunked.parameters()):
        assert torch.allclose(p_full, p_chunked, atol=1e-5)


def test_train_robust_classifier_with_augment_copies_runs_end_to_end(small_data):
    X_train, X_test, y_train, y_test = small_data
    model = FaceIdentityClassifier(num_identities=40, unfreeze_full=True)

    history = train_robust_classifier(
        model,
        X_train,
        y_train,
        sigma=0.05,
        epochs=3,
        augment_copies=2,
        geometric_augment=True,
        val_images=X_test,
        val_labels=y_test,
    )
    assert len(history["train_losses"]) == 3
    assert len(history["val_accuracies"]) == 3
