#!/usr/bin/env bash
# Despliega la web estática (web/) en el EC2 compartido con noname.
# Uso: EC2_KEY=~/Downloads/noname.pem ./web/deploy.sh
# El Caddy de noname la sirve en https://quantum.<dominio> (bloque en noname/deploy/Caddyfile).
set -euo pipefail
KEY="${EC2_KEY:?define EC2_KEY con la ruta de la clave SSH}"
HOST="${EC2_HOST:-ubuntu@13.39.35.205}"
cd "$(dirname "$0")/.."
python3 web/build_data.py
ssh -i "$KEY" "$HOST" 'mkdir -p ~/quantum-web/site'
rsync -az --delete -e "ssh -i $KEY" --exclude build_data.py --exclude README.md --exclude deploy.sh web/ "$HOST":~/quantum-web/site/
# El contenedor monta la carpeta en solo lectura: basta con arrancarlo una vez.
ssh -i "$KEY" "$HOST" 'docker ps --format "{{.Names}}" | grep -qx quantum-web || docker run -d --name quantum-web \
  --restart unless-stopped --network edge --network-alias quantum-web --memory 64m \
  -v /home/ubuntu/quantum-web/site:/srv:ro caddy:2-alpine caddy file-server --root /srv --listen :80'
curl -fsS -o /dev/null https://quantum.13-39-35-205.sslip.io/ && echo "ok: https://quantum.13-39-35-205.sslip.io/"
