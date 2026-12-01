"""Prepara los datos y las imágenes de la web (`web/`) desde el repo.

    python web/build_data.py

Copia el caso precalculado de la presentación (decisión real #2) y
exporta a `web/data/demo.json` lo que la demo necesita para auditar en el
navegador: el registro de la decisión, su entrada de Rekor y el registro de
auditoría de la semilla (ya consumida y publicada). Nada secreto.
"""

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PRE = ROOT / "pitch_demo" / "precomputed"


def main() -> None:
    case = json.loads((PRE / "case.json").read_text())
    log = json.loads((ROOT / "seed_pool" / "inference_log.json").read_text())
    entry = next(e for e in log if e["record"]["sequence"] == case["decision"]["sequence"])
    seed = json.loads((ROOT / "seed_pool" / "auditorias" / f"{entry['record']['seed_id']}.json").read_text())
    a = seed["audit_record"]
    other = sorted(p.stem for p in (ROOT / "seed_pool" / "auditorias").glob("*.json") if p.stem != seed["seed_id"])[0]
    other_commit = json.loads((ROOT / "seed_pool" / "auditorias" / f"{other}.json").read_text())["audit_record"]["commitment_sha256"]

    demo = {
        "case": case,
        "entry": {"record": entry["record"], "record_sha256": entry["record_sha256"],
                  "rekor": {k: entry["rekor_entry"][k] for k in ("uuid", "log_index", "integrated_time")}},
        "seed": {
            "seed_id": seed["seed_id"], "seed_bits_hex": seed["seed_bits_hex"], "xeb": seed["xeb_score"],
            "audit_record": {k: a[k] for k in (
                "counts", "salt", "job_id", "submitted_at", "circuit_seed", "block_height", "block_hash",
                "backend_name", "num_qubits", "depth", "shots", "commitment_sha256", "drand_round",
                "drand_randomness_hex")},
            "tsa": [{"name": t["tsa_name"], "gen_time": t["gen_time"]} for t in a["tsa_tokens"]],
            "rekor": {k: a["rekor_entry"][k] for k in ("uuid", "log_index", "integrated_time")},
        },
        "other_seed": {"seed_id": other, "commitment_sha256": other_commit},
        "commitment_version": "D23-v1",
    }
    (WEB / "data" / "demo.json").write_text(json.dumps(demo, indent=1, ensure_ascii=False))
    for name in ["original.png", "attacked.png", "diff.png", "target.png"] + \
            [f"noisy_{i:02d}.png" for i in range(case["num_thumbs"])]:
        shutil.copy(PRE / name, WEB / "assets" / name)
    shutil.copy(ROOT / "spoofing_cost" / "spoofing_cost_curve.png", WEB / "assets" / "spoofing_cost_curve.png")
    # Tragaperras: las semillas ya consumidas y publicadas, en su orden de generación.
    gen = [x["seed_id"] for x in json.loads((ROOT / "seed_pool" / "generation_log.json").read_text())
           if x.get("accepted") and str(x.get("protocol_version", "")).startswith("D24")]
    published = {p.stem for p in (ROOT / "seed_pool" / "auditorias").glob("*.json")}
    casino = []
    for pos, sid in enumerate(gen):
        if sid not in published:
            continue
        full = json.loads((ROOT / "seed_pool" / "auditorias" / f"{sid}.json").read_text())
        ar = full["audit_record"]
        casino.append({"position": pos, "seed_id": sid, "seed_bits_hex": full["seed_bits_hex"],
                       "audit_record": {k: ar[k] for k in ("counts", "salt", "job_id", "circuit_seed", "block_height",
                                                          "block_hash", "backend_name", "num_qubits", "depth", "shots",
                                                          "commitment_sha256", "drand_round", "drand_randomness_hex", "xeb_score")},
                       "tsa": [{"name": t["tsa_name"], "gen_time": t["gen_time"]} for t in ar["tsa_tokens"]],
                       "rekor": {k: ar["rekor_entry"][k] for k in ("uuid", "log_index", "integrated_time")}})
    (WEB / "data" / "casino_seeds.json").write_text(json.dumps({"commitment_version": "D23-v1", "seeds": casino}, ensure_ascii=False))
    print("ok:", WEB / "data" / "demo.json", "y", len(casino), "semillas para la tragaperras")


if __name__ == "__main__":
    main()
