"""Dataset de identidades para la demo de randomized smoothing.

AT&T/ORL Faces: 40 identidades, 10 fotos cada una, recogidas con
consentimiento explícito en un entorno controlado (Cambridge, dominio
público para investigación) — ver la sección "Decisión de dataset y
modelo" en docs/modules/dp_smoothing.md para el motivo de la elección.
"""

from __future__ import annotations

import numpy as np
import torch
import torch.nn.functional as F
from sklearn.datasets import fetch_olivetti_faces
from sklearn.model_selection import train_test_split

IMAGE_SIZE = 160  # tamaño que espera el extractor de embeddings preentrenado
NUM_IDENTITIES = 40
SAMPLES_PER_IDENTITY = 10


def load_all_faces() -> tuple[torch.Tensor, torch.Tensor]:
    """Carga AT&T/ORL Faces completo, sin dividir (descarga y cachea
    automáticamente vía scikit-learn la primera vez). Devuelve
    (images, labels): 400 imágenes (N, 1, 64, 64) float en [0, 1],
    ordenadas por identidad (10 consecutivas por persona), y sus labels
    (0-39).
    """
    data = fetch_olivetti_faces()
    images = torch.from_numpy(data.images).float().unsqueeze(1)
    labels = torch.from_numpy(data.target).long()
    return images, labels


def load_faces(
    test_size: float = 0.3, random_state: int = 42
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Como `load_all_faces`, pero devuelve (train_images, test_images,
    train_labels, test_labels) ya divididos de forma estratificada.
    """
    images, labels = load_all_faces()
    return train_test_split(
        images, labels, test_size=test_size, stratify=labels, random_state=random_state
    )


def build_identity_grid(images: torch.Tensor, labels: torch.Tensor) -> np.ndarray:
    """Organiza las imágenes en una grid (una columna por identidad, una
    fila por muestra de esa identidad) para verlas todas de un vistazo —
    ancha en vez de alta, más práctica en una página web. Devuelve un
    array uint8 2D listo para `st.image` / `PIL.Image.fromarray`, con un
    separador de 1px entre celdas.
    """
    num_identities = int(labels.max().item()) + 1
    samples_per_identity = int((labels == labels[0]).sum().item())
    h, w = images.shape[-2], images.shape[-1]

    sep = 1
    grid = np.full(
        (
            samples_per_identity * h + (samples_per_identity - 1) * sep,
            num_identities * w + (num_identities - 1) * sep,
        ),
        255,
        dtype=np.uint8,
    )

    imgs_np = (images.squeeze(1).numpy() * 255).astype(np.uint8)  # (N, h, w)
    for identity in range(num_identities):
        col_indices = (labels == identity).nonzero(as_tuple=True)[0]
        for row, idx in enumerate(col_indices):
            y0 = row * (h + sep)
            x0 = identity * (w + sep)
            grid[y0 : y0 + h, x0 : x0 + w] = imgs_np[idx]
    return grid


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
