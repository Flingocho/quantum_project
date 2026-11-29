"""Entrena la cabeza de clasificación de `FaceIdentityClassifier` sobre
el extractor de embeddings congelado.
"""

from __future__ import annotations

import torch
import torch.nn as nn

from .dataset import preprocess_for_embedding
from .model import FaceIdentityClassifier


def train_classifier(
    model: FaceIdentityClassifier,
    train_images: torch.Tensor,
    train_labels: torch.Tensor,
    epochs: int = 30,
    lr: float = 1e-3,
) -> list[float]:
    """Entrena solo `model.classifier` (el extractor ya está congelado
    por construcción). Devuelve la loss de cada época.

    El extractor no cambia durante el entrenamiento, así que sus
    embeddings se calculan una sola vez de antemano en vez de rehacer el
    forward completo en cada época — mismo resultado, mucho más rápido.
    """
    model.train()
    optimizer = torch.optim.Adam(model.classifier.parameters(), lr=lr)
    loss_fn = nn.CrossEntropyLoss()

    with torch.no_grad():
        embeddings = model.embedder(preprocess_for_embedding(train_images))

    losses = []
    for _ in range(epochs):
        optimizer.zero_grad()
        logits = model.classifier(embeddings)
        loss = loss_fn(logits, train_labels)
        loss.backward()
        optimizer.step()
        losses.append(loss.item())
    return losses


def train_classifier_noise_augmented(
    model: FaceIdentityClassifier,
    train_images: torch.Tensor,
    train_labels: torch.Tensor,
    sigma: float,
    epochs: int = 30,
    lr: float = 1e-3,
) -> list[float]:
    """Igual que `train_classifier`, pero añadiendo ruido Gaussiano
    N(0, sigma²) a las imágenes de entrada en CADA época, antes de pasar
    por el extractor — la receta de Cohen et al. (2019, sección 4.1):
    entrenar el clasificador con el mismo sigma con el que luego se va a
    certificar, para que aprenda a tolerar ese nivel de ruido en vez de
    verlo solo en inferencia.

    A diferencia de `train_classifier`, aquí el embedding NO se puede
    precalcular una sola vez: cada época ve una imagen distinta (mismo
    contenido + ruido nuevo), así que el extractor congelado se vuelve a
    ejecutar en cada época. Mucho más lento — ver el benchmark en
    `docs/modules/dp_smoothing.md`.
    """
    model.train()
    optimizer = torch.optim.Adam(model.classifier.parameters(), lr=lr)
    loss_fn = nn.CrossEntropyLoss()

    losses = []
    for _ in range(epochs):
        noise = torch.randn_like(train_images) * sigma
        noisy_images = torch.clamp(train_images + noise, 0.0, 1.0)
        with torch.no_grad():
            embeddings = model.embedder(preprocess_for_embedding(noisy_images))

        optimizer.zero_grad()
        logits = model.classifier(embeddings)
        loss = loss_fn(logits, train_labels)
        loss.backward()
        optimizer.step()
        losses.append(loss.item())
    return losses


@torch.no_grad()
def evaluate_accuracy(
    model: FaceIdentityClassifier, images: torch.Tensor, labels: torch.Tensor
) -> float:
    model.eval()
    logits = model(images)
    predicted = logits.argmax(dim=1)
    return (predicted == labels).float().mean().item()
