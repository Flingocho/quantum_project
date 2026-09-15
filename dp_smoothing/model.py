"""Pipeline de clasificación de identidades: extractor de embeddings
preentrenado (congelado) + una capa de clasificación pequeña entrenada
sobre las identidades del dataset.

Implementado como un único `nn.Module` diferenciable de punta a punta
(imagen -> logits), a propósito: el ataque PGD (más adelante) necesita
poder retropropagar el gradiente hasta la imagen de entrada, no solo
hasta los embeddings — por eso el forward nunca usa `torch.no_grad()`,
solo congela los *parámetros* del extractor (`requires_grad=False`).
"""

from __future__ import annotations

import torch
import torch.nn as nn
from facenet_pytorch import InceptionResnetV1

from .dataset import NUM_IDENTITIES, preprocess_for_embedding

EMBEDDING_DIM = 512


class FaceIdentityClassifier(nn.Module):
    def __init__(self, num_identities: int = NUM_IDENTITIES):
        super().__init__()
        self.embedder = InceptionResnetV1(pretrained="vggface2")
        for param in self.embedder.parameters():
            param.requires_grad = False
        # Un nn.Module recién construido empieza en modo training=True
        # por defecto en PyTorch, incluso antes de llamar a .train()/
        # .eval() explícitamente — sin esto, el BatchNorm del extractor
        # arrancaría en modo training y fallaría con batches de tamaño 1
        # (justo el caso del ataque PGD, que ataca una imagen a la vez).
        self.embedder.eval()
        self.classifier = nn.Linear(EMBEDDING_DIM, num_identities)

    def train(self, mode: bool = True) -> "FaceIdentityClassifier":
        super().train(mode)
        # El extractor congelado se queda siempre en modo eval (para que
        # su BatchNorm use las estadísticas ya aprendidas, no las del
        # batch actual) aunque se entrene la cabeza de clasificación.
        self.embedder.eval()
        return self

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        """images: (N, 1, 64, 64) float en [0, 1] -> logits (N, num_identities)."""
        x = preprocess_for_embedding(images)
        embeddings = self.embedder(x)
        return self.classifier(embeddings)
