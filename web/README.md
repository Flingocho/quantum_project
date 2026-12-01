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
| `index.html` | La portada comercial. |
| `demo.html` | La demo interactiva, en página propia. |
| `styles.css`, `app.js` | Estilos compartidos y la lógica de la demo (solo la carga `demo.html`). |
| `data/demo.json` | Decisión real #2, su entrada de Rekor y la auditoría de su semilla (todo público). |
| `assets/` | Imágenes del caso precalculado (`pitch_demo/precomputed/`) y la curva de `spoofing_cost/`. |
| `build_data.py` | Regenera `data/` y `assets/` desde el repo. |
| `deploy.sh` | Sube la web al EC2. |

Probar en local: `python3 -m http.server -d web 8000` y abrir
http://localhost:8000 (WebCrypto necesita `localhost` o HTTPS).

## Despliegue

Web estática servida por un contenedor `caddy:2-alpine` (`file-server`)
detrás de un proxy inverso. `deploy.sh` regenera los datos, sincroniza los
ficheros y arranca el contenedor si no existe.
