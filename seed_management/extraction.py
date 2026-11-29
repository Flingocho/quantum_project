"""Convierte el resultado de un experimento RCS+XEB del Bloque 1 en una
semilla validada por XEB (Bloque 2).

Se llama "validada por XEB", no "certificada": XEB es evidencia de
fidelidad del muestreo, no una certificación criptográfica formal con
cota de entropía demostrada (ver D4 en docs/DECISIONS.md y el protocolo de
certified randomness que este proyecto no implementa) — el nombre debe
dejarlo claro, no solo la prosa que lo explica.

Ver docs/ARCHITECTURE.md Bloque 1: "los bitstrings que superan el umbral de
fidelidad se convierten en la semilla validada por XEB". Un circuito con
XEB score fuera de rango no valida nada — ni demasiado bajo (ruido, sin
señal cuántica real) ni demasiado alto (circuito insuficientemente
"mezclado", ver D10 en docs/DECISIONS.md y la nota de profundidad en
docs/modules/rcs_xeb.md).
"""

from __future__ import annotations

import hashlib
import uuid

from .seed_record import XebValidatedSeed

DEFAULT_MIN_XEB = 0.5
DEFAULT_MAX_XEB = 1.5


def serialize_counts(counts: dict[str, int]) -> bytes:
    """Serialización determinista de todos los (bitstring, nº de veces
    observado): cualquiera con los mismos counts obtiene los mismos bytes."""
    return "|".join(f"{bs}:{c}" for bs, c in sorted(counts.items())).encode("ascii")


def combine_seed_bits(counts: dict[str, int], extra_entropy: bytes = b"") -> bytes:
    """SHA-512(counts serializados ‖ extra_entropy): 64 bytes = 512 bits.
    La usa también el auditor (seed_management/audit.py) para recalcular
    la semilla."""
    return hashlib.sha512(serialize_counts(counts) + extra_entropy).digest()


class SeedExtractionError(ValueError):
    """El resultado no pasa el control de calidad — no se valida una
    semilla a partir de él."""


def extract_xeb_validated_seed(
    counts: dict[str, int],
    xeb_score: float,
    num_qubits: int,
    depth: int,
    backend_name: str,
    circuit_seed_source: str,
    min_xeb: float = DEFAULT_MIN_XEB,
    max_xeb: float = DEFAULT_MAX_XEB,
    extra_entropy: bytes = b"",
    extra_entropy_sources: list[str] | None = None,
    audit_record: dict | None = None,
) -> XebValidatedSeed:
    """Extrae una `XebValidatedSeed` de 512 bits (SHA-512) a partir de los
    bitstrings observados, si el XEB score está dentro del rango
    aceptable.

    Los bitstrings crudos observados no son perfectamente uniformes (hay
    sesgo estadístico, más aún con ruido de hardware real) — por eso se
    pasan por una función de extracción criptográfica (hash) antes de
    usarse como semilla, siguiendo el patrón estándar de "conditioning"
    de NIST SP 800-90B, en vez de usarlos directamente.

    `extra_entropy`: bytes de una o más fuentes de entropía adicionales,
    independientes de la medición cuántica, que se mezclan en el mismo
    hash (D19 en docs/DECISIONS.md — p.ej. una ronda de drand y/o el hash de
    un bloque de Bitcoin). Combinar por hash fuentes independientes es
    práctica estándar: el resultado es al menos tan impredecible como la
    mejor de las fuentes, y un atacante necesitaría comprometerlas
    todas, no solo una, para predecir la semilla final. Por defecto
    vacío — no cambia el comportamiento de ninguna llamada existente.
    `extra_entropy_sources`: etiquetas legibles de esas fuentes (p.ej.
    `["drand:round=6505699"]`), guardadas como metadata en la semilla
    resultante — nunca los bytes de entropía en sí.
    `audit_record`: datos para auditar la semilla tras consumirla (D23,
    ver seed_management/audit.py). Se guarda tal cual en la semilla.
    """
    if not (min_xeb <= xeb_score <= max_xeb):
        raise SeedExtractionError(
            f"XEB score {xeb_score:.3f} fuera del rango aceptable "
            f"[{min_xeb}, {max_xeb}] — el circuito no pasa el control de "
            "calidad, no se valida una semilla a partir de él."
        )
    if not counts:
        raise SeedExtractionError("No hay bitstrings observados que extraer.")

    digest = combine_seed_bits(counts, extra_entropy)

    return XebValidatedSeed(
        id=str(uuid.uuid4()),
        bits=digest,
        xeb_score=xeb_score,
        num_qubits=num_qubits,
        depth=depth,
        backend_name=backend_name,
        circuit_seed_source=circuit_seed_source,
        extra_entropy_sources=extra_entropy_sources or [],
        audit_record=audit_record,
    )
