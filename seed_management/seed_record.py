"""Formato de la semilla validada por XEB (el dato que produce el Bloque 1
y consume el Bloque 2).

No confundir con la "semilla del circuito" del Bloque 1 (el entero que
decide qué rotaciones/entrelazamiento tiene el circuito, derivado del
hash de blockchain o manual — ver `rcs_xeb/public_seed.py`). Esta es una
cosa distinta: los bits derivados del *resultado* de ejecutar ese
circuito, una vez verificado con XEB, listos para sembrar el DRBG.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class XebValidatedSeed:
    id: str
    bits: bytes
    xeb_score: float
    num_qubits: int
    depth: int
    backend_name: str
    circuit_seed_source: str  # "manual" | "public" — ver public_seed.py
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    consumed: bool = False
    consumed_at: str | None = None
    extra_entropy_sources: list[str] = field(default_factory=list)  # p.ej.
    # ["drand:round=6505699", "bitcoin:height=968999"] si la semilla
    # combina la medición cuántica con otras fuentes públicas
    # independientes (D19 en docs/DECISIONS.md) — vacío si no se combinó
    # nada, que es el caso por defecto y el de toda semilla anterior a
    # D19.
    audit_record: dict | None = None  # D23: todo lo necesario para que un
    # tercero audite la semilla una vez consumida (counts, sal, sellos
    # RFC 3161, ronda de drand, bloque de Bitcoin, job_id). Contiene los
    # counts, así que solo vive dentro de la reserva cifrada y solo se
    # exporta tras consumir la semilla (ver SeedStore.export_audit). None
    # en toda semilla anterior a D23.

    @property
    def num_bits(self) -> int:
        return len(self.bits) * 8

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["bits"] = self.bits.hex()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> XebValidatedSeed:
        d = dict(d)
        d["bits"] = bytes.fromhex(d["bits"])
        return cls(**d)
