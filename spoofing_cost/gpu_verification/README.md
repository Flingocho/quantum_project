# Verificación en un portátil con GPU

¿Cuánto cuesta **verificar** que unas muestras salieron de verdad de un
circuito cuántico (calcular su XEB), con el hardware de un portátil?
Complementa a `spoofing_cost/`, que mide cuánto cuesta **falsificarlas**.

Medido el 30 nov 2026 en una NVIDIA GeForce RTX 3060 Laptop (6 GB de VRAM),
16 hilos y 15 GB de RAM, con PyTorch 2.14 + CUDA 13.2. Circuitos: los
mismos en rejilla de `spoofing_cost_curve.py` (`grid_circuit`, profundidad
16). Datos completos en `results.json`.

## Resultados

| Qubits | Método | Tiempo | Nota |
|---|---|---|---|
| 25 | vector de estado (GPU) | 4,3 s | coincide con Qiskit (diferencia 1e-9) |
| 27 | vector de estado (GPU) | 18 s | límite de memoria con este método |
| 28 | vector de estado (GPU) | — | no cabe en 6 GB |
| 36 | red tensorial (GPU) | 0,2 s por amplitud | |
| 42 | red tensorial (GPU) | 1,9 s por amplitud | |
| 49 | red tensorial (GPU) | 11,3 s por amplitud | |
| 64 | red tensorial (GPU) | ~1,2 h por amplitud | estimado (1e14 operaciones), no contraído |

En 25 qubits la amplitud calculada por red tensorial coincide con la del
vector de estado. La búsqueda del orden de contracción (cotengra, ~100 s)
se hace una vez por circuito y vale para todas sus amplitudes.

## Cuánto tarda verificar una semilla

Para demostrar con confianza alta (5 σ) que el XEB es real hacen falta del
orden de (5 / XEB)² amplitudes, porque el estimador tiene desviación
~1/√N. Con el XEB que predice el modelo de hardware en rejilla nativa:

| Circuito | XEB esperado | Amplitudes | Tiempo en este portátil |
|---|---|---|---|
| 42 qubits | ~0,2 | ~600 | ~20 min |
| 49 qubits | ~0,13 | ~1.500 | ~4–5 h |
| 64 qubits | ~0,06 | ~7.000 | meses: hace falta GPU en la nube o supercomputación |

## Qué significa

- **Con vector de estado, verificar cuesta lo mismo que falsificar** (una
  simulación sirve para las dos cosas): no hay margen de seguridad.
- **Con redes tensoriales en circuitos de ~49 qubits** el verificador puede
  tardar horas mientras el atacante solo tiene la ventana entre el reto y
  el sello (~20 s). Falsificar a tiempo exigiría del orden de 100–200 veces
  la potencia de esta GPU (estimación de orden de magnitud, no un ataque
  medido).
- Conclusión práctica: un piloto con circuitos de ~49 qubits en IBM
  Nighthawk se puede verificar con un portátil con GPU en unas horas; para
  64 qubits o garantía frente a un superordenador, GPU en la nube o un
  centro de supercomputación.

## Límites

- El XEB esperado (0,13 a 49 qubits) sale del modelo de
  `spoofing_cost_curve.py`, no de una medida en Nighthawk: es lo primero que
  habría que medir en un piloto.
- La red tensorial calcula amplitudes exactas; un atacante con métodos
  aproximados que aprovechen la baja fidelidad podría reducir su coste
  (ver la nota sobre métodos aproximados en `../README.md`).

## Reproducir

`sv_bench.py` solo necesita el entorno del proyecto con PyTorch con CUDA.
`tn_bench.py` necesita además `quimb` y `cotengra`
(`pip install --target <carpeta> quimb cotengra` y `PYTHONPATH=<carpeta>`).

```bash
python spoofing_cost/gpu_verification/sv_bench.py sv.json '[[4,4],[5,5],[3,9]]'
PYTHONPATH=<carpeta> python spoofing_cost/gpu_verification/tn_bench.py 7 7 90
```
