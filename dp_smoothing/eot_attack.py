"""Ataque adversario adaptativo contra el clasificador SUAVIZADO (no el
modelo base) — Expectation over Transformation (Athalye et al., 2018,
"Synthesizing Robust Adversarial Examples"), el mismo mecanismo que usa
SmoothAdv (Salman et al., 2019) para atacar randomized smoothing de
forma consciente de la defensa.

Por qué existe este módulo aparte de `attack.py`: el ataque de
`attack.py` (`pgd_targeted_attack`) optimiza la perturbación contra el
modelo base, sin ruido — un ataque *no adaptativo* respecto a la
defensa de smoothing. Es el patrón de riesgo que describen Athalye et
al.: un ataque de referencia que nunca tuvo en cuenta la defensa al
optimizar demuestra menos de lo que parece (ver "Alcance real de la
contribución" en `docs/project.md`, y D17/D18 en `docs/DECISIONS.md`). Este
módulo cierra esa pregunta con un ataque que sí conoce la defensa.

Detalle importante del modelo de amenaza: el atacante aquí usa
`torch.randn` para su propia estimación de gradiente, NO el DRBG del
Bloque 2 — no necesita los bits concretos del defensor, solo conocer la
distribución del ruido (sigma), que es pública por diseño. Es
exactamente el modelo de amenaza que randomized smoothing certifica
frente a (D7): un atacante que conoce el algoritmo y sigma por
completo, pero no la semilla ni el estado del DRBG. Si este ataque
tuviera éxito, no sería porque "adivinó" el ruido del defensor — sería
porque el propio mecanismo de smoothing, a este sigma, no basta.
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

from .model import FaceIdentityClassifier


def eot_pgd_targeted_attack(
    model: FaceIdentityClassifier,
    image: torch.Tensor,
    target_label: int,
    sigma: float,
    epsilon: float = 0.02,
    alpha: float = 0.002,
    steps: int = 50,
    samples_per_step: int = 16,
) -> torch.Tensor:
    """PGD dirigido adaptativo (EOT) contra `model` bajo ruido gaussiano
    N(0, sigma²) — el mismo sigma que usará la defensa en
    `randomized_smoothing_predict`/`certify_radius` (`smoothing.py`).

    En cada paso, en vez de un único gradiente sobre la imagen actual,
    se promedia el gradiente de la cross-entropy sobre `samples_per_step`
    copias con ruido fresco — la perturbación resultante está optimizada
    para engañar al clasificador *en expectativa* bajo ese ruido, no
    solo en el punto limpio. Mismos parámetros de perturbación
    (epsilon, norma L-infinito) que `attack.py::pgd_targeted_attack`,
    para que los dos ataques sean directamente comparables.
    """
    model.eval()
    original = image.clone().detach()
    target = torch.tensor([target_label]).repeat(samples_per_step)
    perturbed = original.clone().detach()

    for _ in range(steps):
        perturbed.requires_grad_(True)
        noise = torch.randn((samples_per_step, *perturbed.shape[1:])) * sigma
        noisy_batch = torch.clamp(perturbed + noise, 0.0, 1.0)
        logits = model(noisy_batch)
        loss = F.cross_entropy(logits, target)
        (grad,) = torch.autograd.grad(loss, perturbed)

        with torch.no_grad():
            perturbed = perturbed - alpha * grad.sign()
            perturbed = torch.clamp(perturbed, original - epsilon, original + epsilon)
            perturbed = torch.clamp(perturbed, 0.0, 1.0)

    return perturbed.detach()
