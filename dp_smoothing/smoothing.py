"""Randomized smoothing (Cohen et al.): defiende una predicción votando
entre muchas copias de la imagen con ruido Gaussiano añadido — el mismo
ruido genuinamente aleatorio validado por XEB en el Bloque 1 y expandido
por el DRBG del Bloque 2, no un generador cualquiera.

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
from scipy.stats import beta, norm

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


def _clopper_pearson_lower_bound(successes: int, trials: int, alpha: float) -> float:
    """Cota inferior de confianza exacta (Clopper-Pearson) para una
    proporción binomial, al nivel de confianza `1 - alpha`: con
    probabilidad `1 - alpha`, la proporción real es al menos el valor
    devuelto. Es el mismo método que usa la implementación de referencia
    de Cohen et al. (2019) para `pABar` en CERTIFY — equivalente a
    `statsmodels.stats.proportion.proportion_confint(successes, trials,
    alpha=2*alpha, method="beta")[0]`, pero calculado directamente con
    `scipy.stats.beta` para no añadir esa dependencia solo por esto.
    """
    if successes == 0:
        return 0.0
    return float(beta.ppf(alpha, successes, trials - successes + 1))


@dataclass
class CertificationResult:
    predicted_label: int
    abstained: bool
    radius: float
    p_a_lower_bound: float
    n_a: int
    n0: int
    n: int
    alpha: float


def certify_radius(
    model: FaceIdentityClassifier,
    image: torch.Tensor,
    drbg_generate,
    sigma: float,
    n0: int = 100,
    n: int = 1000,
    alpha: float = 0.001,
) -> CertificationResult:
    """Radio de robustez L2 **certificado** (Cohen et al. 2019, `CERTIFY`),
    no el voto mayoritario empírico de `randomized_smoothing_predict`.

    Dos tandas de muestras de la MISMA fuente de ruido (misma semilla
    validada por XEB, expandida por el DRBG — D5 del proyecto: una semilla
    puede alimentar tantas muestras como haga falta sin gastar una nueva):

    1. `n0` muestras para escoger la clase más votada `cAHat` — evita
       hacer trampa (chequear con la misma tanda que se usó para elegir
       la hipótesis infla la confianza real).
    2. `n` muestras (independientes de las de arriba) para estimar una
       cota inferior de confianza `1 - alpha` sobre la probabilidad real
       de que el modelo prediga `cAHat` bajo el ruido (`pABar`, vía
       Clopper-Pearson exacto).

    Si `pABar > 1/2`, el radio devuelto es `sigma * Phi^-1(pABar)`: el
    modelo está garantizado a predecir `cAHat` en cualquier punto dentro
    de esa bola L2 alrededor de la imagen, con probabilidad `1 - alpha`
    sobre el muestreo. Si `pABar <= 1/2` no hay garantía posible con estas
    `n` muestras — `abstained=True`, sin radio.

    Nota honesta (ver D7/D15 en docs/DECISIONS.md y docs/modules/dp_smoothing.md):
    esta garantía es sobre el radio de smoothing, no mejora por usar
    randomness auditable frente a un buen CSPRNG — lo que aporta la
    randomness auditable es la procedencia verificable del propio ruido
    con el que se calcula este radio, no el número en sí. Además, el
    ataque PGD de `attack.py` está acotado en norma L-infinito y este
    radio está en norma L2 — no son directamente comparables sin
    convertir entre normas.
    """
    selection = randomized_smoothing_predict(
        model, image, drbg_generate, sigma=sigma, num_samples=n0, num_examples=0
    )
    c_a_hat = selection.winning_label

    estimation = randomized_smoothing_predict(
        model, image, drbg_generate, sigma=sigma, num_samples=n, num_examples=0
    )
    n_a = estimation.votes_per_label.get(c_a_hat, 0)

    p_a_lower = _clopper_pearson_lower_bound(n_a, n, alpha)

    if p_a_lower <= 0.5:
        return CertificationResult(
            predicted_label=c_a_hat,
            abstained=True,
            radius=0.0,
            p_a_lower_bound=p_a_lower,
            n_a=n_a,
            n0=n0,
            n=n,
            alpha=alpha,
        )

    radius = sigma * float(norm.ppf(p_a_lower))
    return CertificationResult(
        predicted_label=c_a_hat,
        abstained=False,
        radius=radius,
        p_a_lower_bound=p_a_lower,
        n_a=n_a,
        n0=n0,
        n=n,
        alpha=alpha,
    )
