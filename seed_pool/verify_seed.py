"""Auditoría de una semilla ya consumida (D23 en docs/DECISIONS.md).

Dos usos:

    # 1. Quien tiene la reserva exporta una semilla CONSUMIDA:
    ./.venv/bin/python3 seed_pool/verify_seed.py --export <seed_id> > auditoria.json
    #    (--simulator para la reserva del modo simulador)

    # 2. Cualquiera la verifica, sin acceso a la reserva:
    ./.venv/bin/python3 seed_pool/verify_seed.py auditoria.json

    # 3. Completitud (D24): ¿hay intentos publicados en Rekor que el
    #    registro no declara?
    ./.venv/bin/python3 seed_pool/verify_seed.py --completeness seed_pool/generation_log.json
    #    (--simulator para comprobar el registro del simulador contra Rekor staging)

La verificación recalcula cada paso (compromiso, sellos RFC 3161 de las
dos TSA, orden respecto a drand, ronda de drand, bloque de Bitcoin,
semilla y XEB) y dice qué cuadra y qué no. También dice qué queda fuera
de alcance: el origen cuántico de los counts y el job de IBM. Ver
`seed_management/audit.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from seed_management.audit import audit_completeness, audit_passed, verify_audit_record
from seed_management.store import SeedStore, SeedStoreError

SIMULATOR_STORE_DIR = (
    Path(__file__).resolve().parent.parent / "seed_management" / ".seed_store_simulator"
)

_MARK = {True: "OK  ", False: "FALLA", None: "  -  "}


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditoría de una semilla ya consumida (D23).")
    parser.add_argument("file", nargs="?", help="JSON exportado con --export")
    parser.add_argument("--export", metavar="SEED_ID", help="exporta una semilla consumida")
    parser.add_argument("--simulator", action="store_true", help="usa la reserva del modo simulador")
    parser.add_argument("--offline", action="store_true", help="no consulta drand ni Blockstream")
    parser.add_argument("--completeness", metavar="LOG",
                        help="compara todas las entradas de la clave en Rekor con este registro")
    args = parser.parse_args()

    if args.completeness:
        instance = "staging" if args.simulator else "production"
        log_entries = json.loads(Path(args.completeness).read_text())
        # Los registros de decisión (D26) se publican con la misma clave.
        inference = Path(args.completeness).with_name(
            "inference_log_simulator.json" if args.simulator else "inference_log.json")
        decisions = ({e["record_sha256"] for e in json.loads(inference.read_text()) if e.get("record_sha256")}
                     if inference.exists() else set())
        checks = audit_completeness(log_entries, instance, decision_digests=decisions)
        print(f"Completitud del registro {args.completeness} frente a Rekor ({instance})\n")
        for c in checks:
            print(f"  [{_MARK[c.ok]}] {c.name}: {c.detail}")
        passed = audit_passed(checks)
        print("\nResultado:", "COMPLETO" if passed else "NO completo: hay intentos sin declarar")
        return 0 if passed else 1

    if args.export:
        store = SeedStore(storage_dir=SIMULATOR_STORE_DIR) if args.simulator else SeedStore()
        try:
            exported = store.export_audit(args.export)
        except SeedStoreError as exc:
            print(f"No se puede exportar: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(exported, indent=2, ensure_ascii=False))
        if not args.simulator:
            # Reserva real: la auditoría se guarda en seed_pool/auditorias/ y
            # se publica en el registro (commit-reveal: la semilla ya se usó).
            destino = Path(__file__).resolve().parent / "auditorias" / f"{args.export}.json"
            if not destino.exists():
                destino.write_text(json.dumps(exported, indent=2, ensure_ascii=False))
            from publicar_registro import publicar_en_segundo_plano
            publicar_en_segundo_plano(f"auditoría {args.export}")
            print(f"guardada en {destino.relative_to(Path.cwd()) if destino.is_relative_to(Path.cwd()) else destino}; "
                  "publicándose en auditable-randomness-log", file=sys.stderr)
        return 0

    if not args.file:
        parser.error("indica el fichero JSON a verificar, o --export SEED_ID")

    data = json.loads(Path(args.file).read_text())
    checks = verify_audit_record(data["audit_record"], data["seed_bits_hex"], online=not args.offline)
    print(f"Auditoría de la semilla {data['seed_id']}\n")
    for c in checks:
        print(f"  [{_MARK[c.ok]}] {c.name}: {c.detail}")
    passed = audit_passed(checks)
    print("\nResultado:", "SUPERA la auditoría" if passed else "NO supera la auditoría")
    print("(Las líneas con '-' no se pueden comprobar desde fuera; ver la explicación de cada una.)")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
