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


@torch.no_grad()
def evaluate_accuracy(
    model: FaceIdentityClassifier, images: torch.Tensor, labels: torch.Tensor
) -> float:
    model.eval()
    logits = model(images)
    predicted = logits.argmax(dim=1)
    return (predicted == labels).float().mean().item()
