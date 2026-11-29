"""Ataque adversario dirigido (PGD) sobre `FaceIdentityClassifier`.

Mismo mecanismo que las gafas adversarias de Sharif et al. (perturbación
optimizada contra el gradiente del propio modelo para forzar una
identidad concreta), sin la parte física de fabricar/imprimir nada — ver
"Objetivo de la demo" en docs/modules/dp_smoothing.md.
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

from .model import FaceIdentityClassifier


def pgd_targeted_attack(
    model: FaceIdentityClassifier,
    image: torch.Tensor,
    target_label: int,
    epsilon: float = 0.15,
    alpha: float = 0.01,
    steps: int = 50,
) -> torch.Tensor:
    """Perturba `image` (1, 1, 64, 64) para que el modelo la clasifique
    como `target_label`, con Projected Gradient Descent dirigido:

    - En cada paso, se calcula el gradiente de la cross-entropy respecto
      a la imagen actual, usando `target_label` como si fuera la
      etiqueta correcta.
    - Se da un paso de tamaño `alpha` en la dirección que MINIMIZA esa
      pérdida (`signo negativo` del gradiente) — hace que el modelo se
      acerque a predecir el objetivo.
    - Se proyecta el resultado dentro de una bola L-infinito de radio
      `epsilon` alrededor de la imagen original (la perturbación nunca
      se aleja más de `epsilon` por píxel) y se recorta a [0, 1] para
      que siga siendo una imagen válida.

    Devuelve la imagen perturbada, del mismo shape que `image`.
    """
    model.eval()
    original = image.clone().detach()
    target = torch.tensor([target_label])
    perturbed = original.clone().detach()

    for _ in range(steps):
        perturbed.requires_grad_(True)
        logits = model(perturbed)
        loss = F.cross_entropy(logits, target)
        (grad,) = torch.autograd.grad(loss, perturbed)

        with torch.no_grad():
            perturbed = perturbed - alpha * grad.sign()
            perturbed = torch.clamp(perturbed, original - epsilon, original + epsilon)
            perturbed = torch.clamp(perturbed, 0.0, 1.0)

    return perturbed.detach()
