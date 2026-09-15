"""Randomized smoothing (Cohen et al.): defiende una predicción votando
entre muchas copias de la imagen con ruido Gaussiano añadido — el mismo
ruido genuinamente aleatorio certificado en el Bloque 1 y expandido por
el DRBG del Bloque 2, no un generador cualquiera.

El ataque (attack.py) optimiza una perturbación muy fina, calibrada
exactamente contra el gradiente del modelo en ese punto concreto. Ruido
Gaussiano lo bastante grande "sacude" esa perturbación fina — cada copia
cae en un punto distinto y algo alejado del original, la mayoría ya no
está calibrada para engañar al modelo, y el voto mayoritario tiende a
volver a la clase correcta.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import torch

from .model import FaceIdentityClassifier

BYTES_PER_UINT32 = 4


def bytes_to_gaussian_noise(random_bytes: bytes, shape: tuple[int, ...], sigma: float) -> np.ndarray:
    """Convierte bytes pseudoaleatorios (del DRBG) en ruido N(0, sigma²)
    de la forma pedida, vía Box-Muller: cada par de floats uniformes en
    [0, 1) se transforma en un par de floats Gaussianos independientes.
    """
    n = int(np.prod(shape))
    n_pairs = (n + 1) // 2
    needed_bytes = n_pairs * BYTES_PER_UINT32 * 2
    if len(random_bytes) < needed_bytes:
        raise ValueError(
            f"Se necesitan {needed_bytes} bytes para {n} valores, se dieron {len(random_bytes)}."
        )

    raw = np.frombuffer(random_bytes[:needed_bytes], dtype="<u4").astype(np.float64)
    u1 = np.clip(raw[:n_pairs] / 2**32, 1e-12, 1.0)  # evitar log(0)
    u2 = raw[n_pairs : 2 * n_pairs] / 2**32

    radius = np.sqrt(-2.0 * np.log(u1))
    z0 = radius * np.cos(2.0 * np.pi * u2)
    z1 = radius * np.sin(2.0 * np.pi * u2)

    z = np.concatenate([z0, z1])[:n]
    return (z * sigma).reshape(shape).astype(np.float32)


@dataclass
class SmoothingResult:
    winning_label: int
    winning_votes: int
    num_samples: int
    votes_per_label: dict[int, int]
    example_noisy_images: list[torch.Tensor]


def randomized_smoothing_predict(
    model: FaceIdentityClassifier,
    image: torch.Tensor,
    drbg_generate,
    sigma: float = 0.25,
    num_samples: int = 100,
    num_examples: int = 2,
) -> SmoothingResult:
    """Genera `num_samples` copias ruidosas de `image`, predice cada una
    y devuelve la clase con más votos.

    `drbg_generate`: callable `(num_bytes) -> bytes` — normalmente
    `HmacDrbg.generate`, pasado como función para no acoplar este módulo
    a `seed_management` más de lo necesario (solo necesita "darme bytes
    pseudoaleatorios bajo demanda").
    """
    model.eval()
    shape = tuple(image.shape)
    bytes_per_sample = ((image.numel() + 1) // 2) * BYTES_PER_UINT32 * 2

    # Generar las N copias ruidosas y clasificarlas todas en un solo
    # forward pass batched, en vez de N pases individuales — la parte
    # cara (el extractor) se beneficia mucho de procesar en lote.
    noisy_batch = torch.empty((num_samples, *shape[1:]))
    for i in range(num_samples):
        random_bytes = drbg_generate(bytes_per_sample)
        noise = bytes_to_gaussian_noise(random_bytes, shape, sigma)
        noisy_batch[i] = torch.clamp(image + torch.from_numpy(noise), 0.0, 1.0)[0]

    examples = [noisy_batch[i : i + 1].clone() for i in range(min(num_examples, num_samples))]

    with torch.no_grad():
        preds = model(noisy_batch).argmax(dim=1)

    votes: dict[int, int] = {}
    for pred in preds.tolist():
        votes[pred] = votes.get(pred, 0) + 1

    winning_label = max(votes, key=votes.get)
    return SmoothingResult(
        winning_label=winning_label,
        winning_votes=votes[winning_label],
        num_samples=num_samples,
        votes_per_label=votes,
        example_noisy_images=examples,
    )
