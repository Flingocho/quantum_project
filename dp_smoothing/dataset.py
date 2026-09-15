"""Dataset de identidades para la demo de randomized smoothing.

AT&T/ORL Faces: 40 identidades, 10 fotos cada una, recogidas con
consentimiento explícito en un entorno controlado (Cambridge, dominio
público para investigación) — ver la sección "Decisión de dataset y
modelo" en modules/dp_smoothing.md para el motivo de la elección.
"""

from __future__ import annotations

import torch
import torch.nn.functional as F
from sklearn.datasets import fetch_olivetti_faces
from sklearn.model_selection import train_test_split

IMAGE_SIZE = 160  # tamaño que espera el extractor de embeddings preentrenado
NUM_IDENTITIES = 40


def load_faces(
    test_size: float = 0.3, random_state: int = 42
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Carga AT&T/ORL Faces (descarga y cachea automáticamente vía
    scikit-learn la primera vez). Devuelve (train_images, test_images,
    train_labels, test_labels): imágenes como tensores (N, 1, 64, 64)
    float en [0, 1], sin preprocesar todavía para el extractor (ver
    `preprocess_for_embedding`).
    """
    data = fetch_olivetti_faces()
    images = torch.from_numpy(data.images).float().unsqueeze(1)  # (N, 1, 64, 64)
    labels = torch.from_numpy(data.target).long()

    return train_test_split(
        images, labels, test_size=test_size, stratify=labels, random_state=random_state
    )


def preprocess_for_embedding(images: torch.Tensor) -> torch.Tensor:
    """(N, 1, H, W) float en [0, 1] -> (N, 3, 160, 160) normalizado a
    [-1, 1], el formato que espera `InceptionResnetV1` (facenet-pytorch).
    Diferenciable respecto a `images` — necesario para el ataque PGD más
    adelante, que retropropaga hasta la imagen de entrada.
    """
    resized = F.interpolate(
        images, size=(IMAGE_SIZE, IMAGE_SIZE), mode="bilinear", align_corners=False
    )
    rgb = resized.repeat(1, 3, 1, 1)
    return (rgb - 0.5) / 0.5
