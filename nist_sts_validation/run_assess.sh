#!/bin/sh
# Automatiza el menú interactivo de `assess` (NIST STS) para no tener que
# teclear las respuestas a mano bajo presión de tiempo durante el
# hackathon. Ver README.md, sección "Cómo correrlo con hardware real".
#
# Uso:
#   ./run_assess.sh <ruta al binario 'assess' compilado> <fichero de datos> \
#       <bits por secuencia> <numero de secuencias>
#
# Ejemplo, tras generate_seed_and_noise.py con los valores por defecto:
#   ./run_assess.sh ~/nist-sts/sts-2.1.2/sts-2.1.2/assess \
#       output/drbg_output.bin 1000000 100
#
# Copia el informe resultante (finalAnalysisReport.txt) y los metadatos
# (metadata.json, drbg_output.sha256, ya generados por
# generate_seed_and_noise.py en output/) a esta misma carpeta — son los
# tres ficheros que lee la sección "Validación NIST STS" de la webapp
# (Bloque 2, ui/app.py). No hace falta tocar el código de la app: en
# cuanto estos ficheros cambian, la webapp muestra el resultado nuevo.

set -eu

if [ $# -lt 4 ]; then
    echo "Uso: $0 <binario assess> <fichero de datos> <bits por secuencia> <numero de secuencias>" >&2
    exit 1
fi

ASSESS_BIN=$(readlink -f "$1")
DATA_FILE=$(readlink -f "$2")
BITS_PER_SEQ="$3"
NUM_SEQ="$4"

if [ ! -x "$ASSESS_BIN" ]; then
    echo "ERROR: '$ASSESS_BIN' no existe o no es ejecutable. ¿Está compilado? Ver README.md." >&2
    exit 1
fi
if [ ! -f "$DATA_FILE" ]; then
    echo "ERROR: no se encuentra el fichero de datos '$DATA_FILE'." >&2
    exit 1
fi

ASSESS_DIR=$(dirname "$ASSESS_BIN")
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)

echo "Ejecutando NIST STS: $NUM_SEQ secuencias de $BITS_PER_SEQ bits sobre $DATA_FILE ..."
# `assess` (código de NIST de 1999-2014) no devuelve un exit code fiable
# — puede salir con 1 tras completar el análisis sin ningún problema.
# La señal real de éxito es que el informe se haya escrito (comprobado
# más abajo), así que se ignora deliberadamente su exit code aquí.
printf "0\n%s\n1\n0\n%s\n1\n" "$DATA_FILE" "$NUM_SEQ" \
    | (cd "$ASSESS_DIR" && "$ASSESS_BIN" "$BITS_PER_SEQ") || true

REPORT="$ASSESS_DIR/experiments/AlgorithmTesting/finalAnalysisReport.txt"
if [ ! -f "$REPORT" ]; then
    echo "ERROR: no se generó $REPORT — revisa la salida de arriba." >&2
    exit 1
fi

cp "$REPORT" "$SCRIPT_DIR/finalAnalysisReport.txt"
echo "Informe copiado a $SCRIPT_DIR/finalAnalysisReport.txt"

if [ -f "$SCRIPT_DIR/output/metadata.json" ]; then
    cp "$SCRIPT_DIR/output/metadata.json" "$SCRIPT_DIR/metadata.json"
    echo "metadata.json actualizado"
fi
if [ -f "$SCRIPT_DIR/output/drbg_output.sha256" ]; then
    cp "$SCRIPT_DIR/output/drbg_output.sha256" "$SCRIPT_DIR/drbg_output.sha256"
    echo "drbg_output.sha256 actualizado"
fi

echo ""
echo "Listo. La sección 'Validación NIST STS' del Bloque 2 en la webapp"
echo "(streamlit run ui/app.py) ya refleja este resultado nuevo."
