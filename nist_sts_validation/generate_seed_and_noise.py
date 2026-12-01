"""Genera los datos a someter a la suite NIST STS (ver README.md en esta
misma carpeta): ejecuta un circuito RCS real, valida el resultado vía
XEB (Bloque 1), y expande la semilla validada por XEB con el DRBG del Bloque 2
hasta el volumen que pide NIST SP 800-22 (100 secuencias de 1.000.000 de
bits por defecto).

Por defecto corre en AerSimulator, igual que la validación ya
documentada en esta carpeta. Para repetirlo con una semilla validada por XEB
sobre hardware cuántico real de IBM durante el hackathon, ver la sección
"Cómo correrlo con hardware real" en README.md — en resumen:

    python generate_seed_and_noise.py --real-backend <nombre_backend> \\
        --num-qubits 8 --depth 16

Cada ejecución con `--public-seed` (activado por defecto) usa el bloque
de Bitcoin más reciente en el momento de correrlo, así que no reproduce
bit-a-bit ningún resultado anterior — es intencional, ver el README.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rcs_xeb.backend import get_real_backend, get_simulator_backend  # noqa: E402
from rcs_xeb.experiment import run_experiment  # noqa: E402
from rcs_xeb.public_seed import PublicSeedError, get_public_seed  # noqa: E402
from seed_management.drbg import HmacDrbg  # noqa: E402
from seed_management.extraction import SeedExtractionError, extract_xeb_validated_seed  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent / "output"
CHUNK = 16 * 1024  # generar en trozos pequeños — HmacDrbg.generate() es
                     # O(n^2) para peticiones grandes de una sola llamada,
                     # ver la nota en README.md y el registro interno de sesiones (Sesión 8).


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--real-backend",
        metavar="NOMBRE",
        default=None,
        help=(
            "Nombre del backend real de IBM Quantum Platform (p.ej. "
            "'ibm_fez'). Requiere credenciales ya guardadas — ver "
            "README.md, sección 'Cómo correrlo con hardware real'. Si se "
            "omite, corre en AerSimulator (comportamiento por defecto)."
        ),
    )
    p.add_argument("--num-qubits", type=int, default=12)
    p.add_argument("--depth", type=int, default=20)
    p.add_argument("--shots", type=int, default=4000)
    p.add_argument(
        "--manual-seed",
        type=int,
        default=None,
        help="Usar esta semilla de circuito en vez de derivarla de Bitcoin.",
    )
    p.add_argument("--num-sequences", type=int, default=100)
    p.add_argument("--bits-per-sequence", type=int, default=1_000_000)
    return p.parse_args()


def main() -> None:
    args = parse_args()
    OUT_DIR.mkdir(exist_ok=True)
    using_real_hardware = args.real_backend is not None

    print("== Paso 1: semilla del circuito ==")
    if args.manual_seed is not None:
        circuit_seed = args.manual_seed
        seed_source = "manual"
        public_meta = None
        print(f"Semilla manual: {circuit_seed}")
    else:
        try:
            pub = get_public_seed(timeout=15.0)
            circuit_seed = pub.seed
            seed_source = "public"
            public_meta = {"block_height": pub.block_height, "block_hash": pub.block_hash}
            print(f"Bloque de Bitcoin #{pub.block_height}, hash {pub.block_hash}")
        except PublicSeedError as exc:
            print(f"Aviso: no se pudo obtener la semilla pública ({exc}), usando manual=42")
            circuit_seed = 42
            seed_source = "manual"
            public_meta = None

    print(f"\n== Paso 2: ejecutar el circuito RCS ({args.num_qubits} qubits, "
          f"profundidad {args.depth}) ==")
    if using_real_hardware:
        print(f"Backend REAL: {args.real_backend} — esto consume cola compartida del "
              "hackathon. Si es la primera vez con este backend en esta sesión, "
              "considera repetir primero con --num-qubits/--depth más bajos para "
              "comprobar el XEB observado antes de escalar.")
        backend = get_real_backend(args.real_backend)
        backend_name = args.real_backend
    else:
        backend = get_simulator_backend()
        backend_name = "aer_simulator"

    t0 = time.perf_counter()
    scores = run_experiment(
        num_qubits=args.num_qubits, depth=args.depth, num_instances=1,
        shots=args.shots, backend=backend, seed=circuit_seed,
    )
    score = scores[0]
    elapsed = time.perf_counter() - t0
    print(f"XEB score: {score.xeb_score:.4f} (en {elapsed:.1f}s"
          f"{', incluye tiempo de cola' if using_real_hardware else ''})")

    print("\n== Paso 3: validar la semilla ==")
    try:
        xeb_seed = extract_xeb_validated_seed(
            counts=score.counts,
            xeb_score=score.xeb_score,
            num_qubits=args.num_qubits,
            depth=args.depth,
            backend_name=backend_name,
            circuit_seed_source=seed_source,
        )
    except SeedExtractionError as exc:
        print(f"\nERROR: {exc}")
        if using_real_hardware:
            print(
                "En hardware real esto puede pasar si el circuito es "
                "demasiado grande/profundo para el nivel de ruido del "
                "dispositivo. Prueba con menos qubits o menos profundidad "
                "(--num-qubits 8 --depth 16 es un punto de partida "
                "razonable) y vuelve a intentarlo."
            )
        raise SystemExit(1) from exc
    print(f"Semilla validada por XEB: id={xeb_seed.id}, {xeb_seed.num_bits} bits, "
          f"XEB={xeb_seed.xeb_score:.4f}, backend={backend_name}")

    print(f"\n== Paso 4: expandir con el DRBG ({args.num_sequences} secuencias x "
          f"{args.bits_per_sequence:,} bits) ==")
    bytes_per_sequence = args.bits_per_sequence // 8
    total_bytes = args.num_sequences * bytes_per_sequence

    drbg = HmacDrbg(entropy=xeb_seed.bits)
    data_path = OUT_DIR / "drbg_output.bin"
    t0 = time.perf_counter()
    written = 0
    with open(data_path, "wb") as f:
        while written < total_bytes:
            n = min(CHUNK, total_bytes - written)
            f.write(drbg.generate(n))
            written += n
    elapsed = time.perf_counter() - t0
    print(f"Escritos {written} bytes ({written / 1024 / 1024:.2f} MB) en "
          f"{elapsed:.2f}s -> {data_path}")

    import hashlib

    sha256 = hashlib.sha256(data_path.read_bytes()).hexdigest()
    (OUT_DIR / "drbg_output.sha256").write_text(sha256 + "\n")

    metadata = {
        "xeb_seed_id": xeb_seed.id,
        "num_bits_seed": xeb_seed.num_bits,
        "xeb_score": xeb_seed.xeb_score,
        "job_id": score.job_id,
        "submitted_at": score.submitted_at,
        "num_qubits": args.num_qubits,
        "depth": args.depth,
        "shots": args.shots,
        "backend_name": backend_name,
        "is_real_hardware": using_real_hardware,
        "circuit_seed_source": seed_source,
        "circuit_seed_value": circuit_seed,
        "public_seed": public_meta,
        "drbg_output_bytes": written,
        "drbg_output_sha256": sha256,
        "drbg_sequences": args.num_sequences,
        "bits_per_sequence": args.bits_per_sequence,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with open(OUT_DIR / "metadata.json", "w") as f:
        json.dump(metadata, f, indent=2)
    print("\nMetadata guardada en", OUT_DIR / "metadata.json")
    print(json.dumps(metadata, indent=2))

    print(
        "\n== Siguiente paso ==\n"
        f"Ejecuta la suite NIST STS sobre {data_path}:\n\n"
        f"    ./run_assess.sh <ruta al binario 'assess' compilado> {data_path} "
        f"{args.bits_per_sequence} {args.num_sequences}\n\n"
        "(ver README.md para compilar 'assess' si aún no lo tienes, y para "
        "copiar el informe final y esta metadata a esta carpeta — la "
        "webapp lee esos ficheros automáticamente en Bloque 2)."
    )


if __name__ == "__main__":
    main()
