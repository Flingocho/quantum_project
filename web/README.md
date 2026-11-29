# web

Web pública del proyecto: presentación comercial y demo interactiva.
En línea en **https://quantum.13-39-35-205.sslip.io/**.

Es estática (HTML, CSS y JS, sin frameworks) y la **auditoría de la demo
se ejecuta en el navegador del visitante**: recalcula con WebCrypto los
mismos hashes que `seed_management/` (registro de la decisión, compromiso
de la semilla, semilla = SHA-512(counts ‖ drand ‖ Bitcoin)) y consulta en
directo Rekor de Sigstore, drand y Blockstream. La simulación del insider
altera una copia del registro, recalcula su hash y muestra que ya no
coincide con lo que Rekor selló al decidir. Regenerar el ruido y los votos
necesita el modelo de IA y se hace con `seed_pool/verify_inference.py`.

| Fichero | Qué es |
|---|---|
| `index.html`, `styles.css`, `app.js` | La página y la demo. |
| `data/demo.json` | Decisión real #2, su entrada de Rekor y la auditoría de su semilla (todo público). |
| `assets/` | Imágenes del caso precalculado (`pitch_demo/precomputed/`) y la curva de `spoofing_cost/`. |
| `build_data.py` | Regenera `data/` y `assets/` desde el repo. |
| `deploy.sh` | Sube la web al EC2. |

Probar en local: `python3 -m http.server -d web 8000` y abrir
http://localhost:8000 (WebCrypto necesita `localhost` o HTTPS).

## Despliegue

EC2 `t3.micro` compartido con noname (el juego) y la web de Vidal. El Caddy
de noname tiene los puertos 80/443 y reparte por dominio; esta web es el
bloque `quantum.{$DOMAIN}` de `noname/deploy/Caddyfile`, que hace
`reverse_proxy` al contenedor `quantum-web` (imagen `caddy:2-alpine` con
`file-server`, unos 11 MB de RAM, límite 64 MB) en la red `edge`.
`deploy.sh` regenera los datos, sincroniza los ficheros y arranca el
contenedor si no existe. Si el contenedor cae, solo esta web da 502.
