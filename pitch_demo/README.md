# pitch_demo

Precálculo del caso de identidades que enseña la presentación
(`ui/pitch_app.py`).

```bash
python pitch_demo/precompute.py
```

Reconstruye la decisión real #2 del registro (`seed_pool/inference_log.json`):
Alice (identidad #34) atacada para que la IA la tome por Bob (#36). Carga
el modelo y la foto registrados, regenera el ruido desde la semilla ya
revelada (`seed_pool/auditorias/`) y **solo guarda si el hash del ruido y
los votos coinciden con lo registrado**.

Salida en `precomputed/`:
- `case.json`: predicciones, confianzas, votos, trozo de píxeles,
  identificadores de la semilla y de la decisión.
- `original.png`, `attacked.png`, `diff.png` (patrón de ruido en blanco y
  negro), `target.png` (Bob), `noisy_00..11.png` (copias con ruido).

Documentación completa: `docs/modules/presentacion.md`.
