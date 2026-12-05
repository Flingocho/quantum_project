"""Publica el registro de intentos, las decisiones y las auditorías en el repo
público de solo añadir (https://github.com/Flingocho/auditable-randomness-log).

Cada intento de generación se publica en Rekor en el momento (D24); si el
registro no se publica también, la comprobación de completitud de un tercero
vería entradas sin declarar. Por eso `generate_pool.py` llama a este script al
terminar cada tanda real, antes de consumir ninguna semilla de esa tanda.

Solo añade: se niega a publicar si un registro nuevo no empieza exactamente
por el ya publicado, o si cambiaría una auditoría ya publicada.

    ./.venv/bin/python3 seed_pool/publicar_registro.py            # copia, commit y push si hay cambios
    ./.venv/bin/python3 seed_pool/publicar_registro.py --sin-push # solo copia y commit

Carpeta del clon: $REGISTRO_DIR o ~/Desktop/auditable-randomness-log.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
REGISTRO = Path(os.environ.get("REGISTRO_DIR", Path.home() / "Desktop" / "auditable-randomness-log"))

LOGS = ["generation_log.json", "inference_log.json"]          # listas de solo añadir
CLAVE = RAIZ / "seed_management" / "rekor_public_key.pem"
LOG_FONDO = Path.home() / ".cache" / "publicar_registro.log"


class RegistroError(RuntimeError):
    pass


def _git(*args: str) -> str:
    r = subprocess.run(["git", "-C", str(REGISTRO), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RegistroError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def _solo_anade_lista(nombre: str) -> None:
    nuevo = json.loads((AQUI / nombre).read_text())
    destino = REGISTRO / nombre
    if destino.exists():
        viejo = json.loads(destino.read_text())
        if nuevo[:len(viejo)] != viejo:
            raise RegistroError(f"{nombre}: el registro local no empieza por el publicado (¿se reescribió algo?)")
    shutil.copyfile(AQUI / nombre, destino)


def _solo_anade_carpeta(origen: Path, destino: Path) -> None:
    destino.mkdir(exist_ok=True)
    for f in sorted(origen.glob("*.json")):
        d = destino / f.name
        if d.exists() and d.read_bytes() != f.read_bytes():
            raise RegistroError(f"auditoría ya publicada distinta: {f.name}")
        if not d.exists():
            shutil.copyfile(f, d)


def publicar(push: bool = True) -> str:
    """Devuelve el hash del commit nuevo, o '' si no había cambios. Un
    candado evita que dos publicaciones simultáneas choquen en git."""
    if not (REGISTRO / ".git").exists():
        raise RegistroError(f"no hay clon del registro en {REGISTRO}")
    with open(REGISTRO / ".git" / "publicar.lock", "w") as candado:
        fcntl.flock(candado, fcntl.LOCK_EX)
        return _publicar(push)


def publicar_en_segundo_plano(motivo: str) -> None:
    """Lanza la publicación en un proceso aparte y vuelve en seguida: no
    bloquea a quien llama (p. ej. la defensa al decidir). Resultado en
    ~/.cache/publicar_registro.log. No hace nada si no hay clon del registro
    (otro equipo, CI, tests)."""
    if not (REGISTRO / ".git").exists():
        return
    LOG_FONDO.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FONDO, "a") as f:
        f.write(f"{datetime.now(timezone.utc).isoformat()} {motivo}\n")
        f.flush()
        subprocess.Popen([sys.executable, str(Path(__file__).resolve())], stdout=f, stderr=f,
                         stdin=subprocess.DEVNULL, start_new_session=True, cwd=str(RAIZ))


def _publicar(push: bool) -> str:
    if _git("ls-remote", "--heads", "origin").strip():      # repo recién creado: aún sin rama
        _git("pull", "--ff-only", "-q")
    for nombre in LOGS:
        _solo_anade_lista(nombre)
    _solo_anade_carpeta(AQUI / "auditorias", REGISTRO / "auditorias")
    if not (REGISTRO / CLAVE.name).exists():
        shutil.copyfile(CLAVE, REGISTRO / CLAVE.name)
    _git("add", "-A")
    if not _git("status", "--porcelain").strip():
        return ""
    log = json.loads((AQUI / "generation_log.json").read_text())
    dec = json.loads((AQUI / "inference_log.json").read_text())
    msg = (f"registro: {len(log)} intentos, {len(dec)} decisiones "
           f"({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')})")
    _git("commit", "-q", "-m", msg)
    if push:
        _git("push", "-q")
    return _git("rev-parse", "--short", "HEAD").strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sin-push", action="store_true")
    a = ap.parse_args()
    try:
        h = publicar(push=not a.sin_push)
    except RegistroError as e:
        sys.exit(f"registro NO publicado: {e}")
    print(f"registro publicado: {h}" if h else "registro: sin cambios")


if __name__ == "__main__":
    main()
