"""Entrena la cabeza de clasificación de `FaceIdentityClassifier` sobre
el extractor de embeddings congelado.
"""

from __future__ import annotations

import torch
import torch.nn as nn

from .model import FaceIdentityClassifier


def train_classifier(
    model: FaceIdentityClassifier,
    train_images: torch.Tensor,
    train_labels: torch.Tensor,
    epochs: int = 30,
    lr: float = 1e-3,
) -> list[float]:
    """Entrena solo `model.classifier` (el extractor ya está congelado
    por construcción). Devuelve la loss media de cada época.
    """
    model.train()
    optimizer = torch.optim.Adam(model.classifier.parameters(), lr=lr)
    loss_fn = nn.CrossEntropyLoss()

    losses = []
    for _ in range(epochs):
        optimizer.zero_grad()
        logits = model(train_images)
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
