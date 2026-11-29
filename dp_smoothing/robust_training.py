"""Fine-tuning parcial del extractor con ruido Gaussiano (Cohen et al.
2019, §4.1: entrenar `g` con el mismo sigma con el que luego se
certifica), para intentar acercar el radio de robustez *certificado*
(`certify_radius`, `smoothing.py`) a la magnitud del ataque real — ver
el hallazgo en `docs/modules/dp_smoothing.md`: entrenar solo la cabeza lineal
sobre el extractor 100% congelado (`train_classifier_noise_augmented`,
`train.py`) tiene un techo de capacidad real, no solo falta de épocas.

Aquí se entrena también la cola del extractor
(`FaceIdentityClassifier(unfreeze_tail=True)`: `block8` + `last_linear` +
`last_bn`), con un learning rate más bajo que el de la cabeza — fine-
tuning parcial estándar, para no destruir de golpe las features
preentrenadas de VGGFace2 con solo ~7 fotos de entrenamiento por
identidad.

El ruido de aumentación de ESTE entrenamiento es aleatoriedad ordinaria
(`torch.randn` / `os.urandom`), nunca pasa por el DRBG ni por semillas
validadas por XEB — esa distinción importa (D7 en docs/DECISIONS.md): la
randomness auditable es la fuente de ruido de la DEFENSA en
inferencia, no un ingrediente del entrenamiento del modelo.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path

import torch
import torch.nn as nn
import torchvision.transforms.v2.functional as TF

from .model import FaceIdentityClassifier
from .smoothing import certify_radius
from .train import evaluate_accuracy

DEFAULT_CHECKPOINT_DIR = Path(__file__).parent / "checkpoints"


def _augment_batch(
    images: torch.Tensor, labels: torch.Tensor, copies: int, geometric: bool
) -> tuple[torch.Tensor, torch.Tensor]:
    """Con `copies=1` y `geometric=False` devuelve `(images, labels)` sin
    tocar — comportamiento por defecto, idéntico al de antes de que
    existiera esta función.

    Con `copies>1`: concatena `copies` copias del batch — cada una
    recibe una transformación geométrica aleatoria distinta (si
    `geometric=True`: flip horizontal, rotación ±15°, traslación ±8%,
    brillo ±15% — todas comparten los mismos parámetros dentro de una
    copia, no por imagen individual, para que el coste sea de `copies`
    llamadas por época y no de `copies × len(images)`) y, más adelante en
    `train_robust_classifier`, cada copia recibe también una realización
    de ruido Gaussiano independiente. Esto persigue dos cosas a la vez:
    más diversidad efectiva de datos (combate el sobreajuste con solo
    ~5-7 fotos de entrenamiento por identidad) y promediar el gradiente
    sobre más realizaciones de ruido por paso (estabiliza el
    entrenamiento a sigma alto — ver la inestabilidad de sigma=0.20 en el
    primer barrido, documentada en `docs/modules/dp_smoothing.md`).
    """
    if copies == 1 and not geometric:
        return images, labels

    batches = []
    for _ in range(copies):
        batch = images
        if geometric:
            if torch.rand(1).item() < 0.5:
                batch = TF.hflip(batch)
            angle = (torch.rand(1).item() * 2 - 1) * 15.0
            max_translate = 0.08 * batch.shape[-1]
            translate = [
                (torch.rand(1).item() * 2 - 1) * max_translate,
                (torch.rand(1).item() * 2 - 1) * max_translate,
            ]
            batch = TF.affine(batch, angle=angle, translate=translate, scale=1.0, shear=0.0)
            brightness = 0.85 + torch.rand(1).item() * 0.3
            batch = TF.adjust_brightness(batch.clamp(0.0, 1.0), brightness)
        batches.append(batch)

    return torch.cat(batches, dim=0), labels.repeat(copies)


def train_robust_classifier(
    model: FaceIdentityClassifier,
    train_images: torch.Tensor,
    train_labels: torch.Tensor,
    sigma: float,
    epochs: int = 200,
    lr_head: float = 1e-2,
    lr_extractor: float = 1e-3,
    weight_decay: float = 1e-4,
    device: str = "cpu",
    val_images: torch.Tensor | None = None,
    val_labels: torch.Tensor | None = None,
    augment_copies: int = 1,
    geometric_augment: bool = False,
    micro_batch_size: int | None = None,
) -> dict[str, list[float]]:
    """Entrena `model.classifier` y la parte descongelada del extractor
    (requiere `model` construido con `unfreeze_tail=True` o
    `unfreeze_full=True` — si ambas son `False` esto degenera en entrenar
    solo la cabeza, igual que `train_classifier`) con ruido Gaussiano
    N(0, sigma²) añadido a la imagen de entrada en cada época.

    A diferencia de `train_classifier`/`train_classifier_noise_augmented`
    (`train.py`), aquí el forward pasa por `model(...)` completo (no por
    `model.embedder(...)` bajo `torch.no_grad()`), para que el gradiente
    llegue también a la parte descongelada del extractor. Qué parámetros
    van en el grupo de LR bajo se detecta automáticamente
    (`p.requires_grad` dentro de `model.embedder`), así que esta función
    funciona igual con `unfreeze_tail` o `unfreeze_full`.

    `augment_copies`/`geometric_augment`: ver `_augment_batch` — combate
    el sobreajuste (~5-7 fotos de entrenamiento por identidad) generando
    más diversidad efectiva por época y promedia el gradiente sobre más
    realizaciones de ruido por paso, sin cambiar el comportamiento por
    defecto (`augment_copies=1, geometric_augment=False` dejan el batch
    intacto).

    `micro_batch_size`: con `unfreeze_full=True`, retropropagar por TODA
    la red (no solo la cola) con un batch grande no cabe en 6GB de VRAM
    (verificado empíricamente: batch=224 ya agota una RTX 3060 laptop).
    Si se da, el batch de la época se trocea en micro-batches de ese
    tamaño, acumulando gradiente (`loss.backward()` varias veces sin
    `zero_grad()` entre medias, cada pérdida ponderada por su tamaño de
    trozo) antes de un único `optimizer.step()` — sigue siendo "un paso
    de gradiente por época" sobre el batch completo, solo que sin tener
    que materializar las activaciones de todo el batch a la vez. `None`
    (por defecto) procesa el batch entero de una vez, igual que antes.

    Devuelve `{"train_losses": [...], "val_accuracies": [...],
    "best_val_epoch": int}` — con `val_accuracies` vacío si no se dan
    `val_images`/`val_labels`. El historial completo (no solo el valor
    final) es lo que permite ver el hueco train/val y detectar
    sobreajuste en vez de mirar solo la loss de la última época.

    Si se dan `val_images`/`val_labels`, al terminar se restaura en
    `model` el estado con mejor `val_accuracy` visto durante el
    entrenamiento (parada temprana por selección de checkpoint, no por
    corte anticipado del bucle) — verificado necesario empíricamente:
    el modelo sigue sobreajustando después de alcanzar su mejor punto de
    validación (loss de entrenamiento sigue bajando, val_accuracy ya no
    mejora o empeora). Sin `val_images`, se devuelve el estado de la
    última época sin más.
    """
    model.to(device)
    train_images = train_images.to(device)
    train_labels = train_labels.to(device)
    if val_images is not None:
        val_images = val_images.to(device)
        val_labels = val_labels.to(device)

    model.train()
    extractor_params = [p for p in model.embedder.parameters() if p.requires_grad]
    param_groups = [{"params": model.classifier.parameters(), "lr": lr_head}]
    if extractor_params:
        param_groups.append({"params": extractor_params, "lr": lr_extractor})
    optimizer = torch.optim.Adam(param_groups, weight_decay=weight_decay)
    loss_fn = nn.CrossEntropyLoss()

    train_losses: list[float] = []
    val_accuracies: list[float] = []
    best_val_acc = -1.0
    best_val_epoch = -1
    best_state = None
    for epoch in range(epochs):
        base_images, base_labels = _augment_batch(
            train_images, train_labels, augment_copies, geometric_augment
        )
        noise = torch.randn_like(base_images) * sigma
        noisy_images = torch.clamp(base_images + noise, 0.0, 1.0)

        optimizer.zero_grad()
        n = noisy_images.shape[0]
        chunk_size = micro_batch_size if micro_batch_size is not None else n
        epoch_loss = 0.0
        for start in range(0, n, chunk_size):
            end = start + chunk_size
            chunk_weight = (end - start) / n
            logits = model(noisy_images[start:end])
            chunk_loss = loss_fn(logits, base_labels[start:end]) * chunk_weight
            chunk_loss.backward()
            epoch_loss += chunk_loss.item()
        optimizer.step()
        train_losses.append(epoch_loss)

        if val_images is not None:
            val_acc = evaluate_accuracy(model, val_images, val_labels)
            model.train()  # evaluate_accuracy deja el modelo en eval()
            val_accuracies.append(val_acc)
            if val_acc > best_val_acc:
                best_val_acc = val_acc
                best_val_epoch = epoch
                best_state = copy.deepcopy(model.state_dict())

    if best_state is not None:
        model.load_state_dict(best_state)

    return {
        "train_losses": train_losses,
        "val_accuracies": val_accuracies,
        "best_val_epoch": best_val_epoch,
    }


@dataclass
class SweepResult:
    sigma: float
    epochs: int
    best_val_epoch: int
    train_loss_at_best: float
    val_accuracy_best: float
    test_accuracy: float
    certified_radius_mean: float
    certified_radius_values: list[float] = field(default_factory=list)
    abstain_rate: float = 0.0
    p_a_lower_mean: float = 0.0


def sweep_sigmas(
    sigmas: list[float],
    train_images: torch.Tensor,
    train_labels: torch.Tensor,
    val_images: torch.Tensor,
    val_labels: torch.Tensor,
    test_images: torch.Tensor,
    test_labels: torch.Tensor,
    num_identities: int,
    epochs: int = 200,
    lr_head: float = 1e-2,
    lr_extractor: float = 1e-3,
    weight_decay: float = 1e-4,
    device: str = "cpu",
    unfreeze_full: bool = False,
    augment_copies: int = 1,
    geometric_augment: bool = False,
    micro_batch_size: int | None = None,
    certify_num_images: int = 5,
    certify_n0: int = 100,
    certify_n: int = 1000,
    certify_alpha: float = 0.001,
    checkpoint_dir: Path | None = DEFAULT_CHECKPOINT_DIR,
) -> list[SweepResult]:
    """Para cada sigma: entrena un `FaceIdentityClassifier` desde cero
    (`unfreeze_full=True` descongela todo el extractor; si no,
    `unfreeze_tail=True` — solo `block8`/`last_linear`/`last_bn`) con
    `train_robust_classifier`, evalúa precisión limpia (val + test) y
    calcula el radio certificado real con `certify_radius` (ya
    implementado en `smoothing.py`) promediado sobre `certify_num_images`
    imágenes de test — un solo número sería poco representativo.

    El entrenamiento corre en `device` (típicamente `"cuda"` si hay GPU:
    el extractor ya no está fijo, así que no se pueden precalcular
    embeddings, y cada época hace un forward+backward completo por
    InceptionResnetV1 — mucho más lento en CPU). La evaluación con
    `certify_radius`/`evaluate_accuracy` se hace siempre en CPU: son
    funciones ya existentes en producción (usadas por la UI) que asumen
    tensores en CPU y no se tocan aquí para no acoplar ese código
    compartido a CUDA.
    """
    results = []
    for sigma in sigmas:
        model = FaceIdentityClassifier(
            num_identities=num_identities, unfreeze_tail=not unfreeze_full, unfreeze_full=unfreeze_full
        )
        history = train_robust_classifier(
            model,
            train_images,
            train_labels,
            sigma=sigma,
            epochs=epochs,
            lr_head=lr_head,
            lr_extractor=lr_extractor,
            weight_decay=weight_decay,
            device=device,
            val_images=val_images,
            val_labels=val_labels,
            augment_copies=augment_copies,
            geometric_augment=geometric_augment,
            micro_batch_size=micro_batch_size,
        )

        model.to("cpu")
        model.eval()
        test_acc = evaluate_accuracy(model, test_images, test_labels)

        radii = []
        p_a_lowers = []
        abstains = 0
        for i in range(certify_num_images):
            image = test_images[i : i + 1]
            cert = certify_radius(
                model,
                image,
                os.urandom,
                sigma=sigma,
                n0=certify_n0,
                n=certify_n,
                alpha=certify_alpha,
            )
            p_a_lowers.append(cert.p_a_lower_bound)
            if cert.abstained:
                abstains += 1
            else:
                radii.append(cert.radius)

        if checkpoint_dir is not None:
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
            torch.save(model.state_dict(), checkpoint_dir / f"robust_sigma_{sigma:.2f}.pt")

        best_epoch = history["best_val_epoch"]
        results.append(
            SweepResult(
                sigma=sigma,
                epochs=epochs,
                best_val_epoch=best_epoch,
                train_loss_at_best=history["train_losses"][best_epoch],
                val_accuracy_best=history["val_accuracies"][best_epoch],
                test_accuracy=test_acc,
                certified_radius_mean=(sum(radii) / len(radii)) if radii else 0.0,
                certified_radius_values=radii,
                abstain_rate=abstains / certify_num_images,
                p_a_lower_mean=sum(p_a_lowers) / len(p_a_lowers),
            )
        )

    return results
