"""Auditoría de las decisiones registradas de la defensa (D26).

    ./.venv/bin/python3 seed_pool/verify_inference.py            # todas
    ./.venv/bin/python3 seed_pool/verify_inference.py --last     # la última
    ./.venv/bin/python3 seed_pool/verify_inference.py --sequence 3

Para cada decisión comprueba que el registro está publicado en Rekor
desde la hora de la decisión, que la semilla supera su auditoría y era la
siguiente en orden, y que regenerando el ruido desde la semilla revelada
el ruido y la decisión son los publicados. Ver
`seed_management/inference_audit.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from seed_management.audit import audit_passed  # noqa: E402
from seed_management.inference_audit import verify_inference  # noqa: E402
from seed_management.inference_log import load_log  # noqa: E402

_MARK = {True: "OK  ", False: "FALLA", None: "  -  "}


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditoría de decisiones de la defensa (D26).")
    parser.add_argument("--sequence", type=int, help="solo esta decisión")
    parser.add_argument("--last", action="store_true", help="solo la última decisión")
    parser.add_argument("--offline", action="store_true", help="no consulta drand, Bitcoin ni IBM")
    parser.add_argument("--no-ibm", action="store_true", help="no consulta el job en IBM")
    parser.add_argument("--json", action="store_true", help="salida en JSON (la usa la interfaz)")
    parser.add_argument("--entry-file", help="audita esta entrada (JSON) en vez de las del registro")
    parser.add_argument("--log", help="ruta del registro de decisiones")
    parser.add_argument("--audits-dir")
    parser.add_argument("--models-dir")
    parser.add_argument("--inputs-dir")
    args = parser.parse_args()

    paths = {k: Path(v) for k, v in (("audits_dir", args.audits_dir), ("models_dir", args.models_dir),
                                     ("inputs_dir", args.inputs_dir)) if v}
    log = load_log(Path(args.log) if args.log else None)
    if args.json:
        entry = json.loads(Path(args.entry_file).read_text()) if args.entry_file else log[-1]
        checks = verify_inference(entry, log, online=not args.offline,
                                  seed_audit_kwargs={"ibm_check": not args.no_ibm}, **paths)
        print(json.dumps({"passed": audit_passed(checks),
                          "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in checks]},
                         ensure_ascii=False))
        return 0
    if not log:
        print("No hay decisiones registradas todavía.")
        return 1
    entries = log
    if args.last:
        entries = [log[-1]]
    elif args.sequence is not None:
        entries = [e for e in log if e["record"]["sequence"] == args.sequence]

    all_ok = True
    for entry in entries:
        rec = entry["record"]
        print(f"Decisión #{rec['sequence']} · semilla {rec['seed_id'][:8]}… · {rec['decided_at']}")
        checks = verify_inference(entry, log, online=not args.offline)
        for c in checks:
            print(f"  [{_MARK[c.ok]}] {c.name}: {c.detail}")
        ok = audit_passed(checks)
        all_ok &= ok
        print("  →", "SUPERA la auditoría" if ok else "NO supera la auditoría", "\n")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
