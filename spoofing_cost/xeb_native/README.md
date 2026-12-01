# Error efectivo por puerta en IBM Heron (circuitos nativos)

Para el piloto en Nighthawk importa un número: el XEB de un circuito de ~49
qubits. Se estima midiendo el **error efectivo por puerta de dos qubits**
(que incluye las de un qubit, las esperas y la diafonía) con circuitos que
solo usan aristas físicas del chip, sin SWAP.

`xeb_native.py` elige un subgrafo conexo bien calibrado, genera circuitos
aleatorios nativos (12, 20 y 27 qubits; profundidad 4, 8 y 16; 2 de cada),
los ejecuta en un trabajo y calcula el XEB **normalizado** con la
probabilidad ideal simulada en GPU. Ajuste:
ln XEB ≈ n·ln(1 − e_lectura) + G·ln(1 − ε).

## Resultado (ibm_marrakesh, 1 dic 2026, trabajo `dc70hlmq4uuc73acbcag`, 12 s de cuota)

| Qubits | Profundidad 4 | 8 | 16 |
|---|---|---|---|
| 12 | 0,82–0,85 | 0,73–0,80 | 0,61–0,65 |
| 20 | 0,66–0,72 | 0,62 | 0,34–0,36 |
| 27 | 0,58–0,65 | 0,58–0,61 | 0,37–0,39 |

- **Error efectivo por puerta de dos qubits: 0,64 %** (la calibración del
  chip da 0,17–0,27 % solo para la puerta; el resto son puertas de un qubit,
  esperas y diafonía).
- Error de lectura efectivo: 0,68 %.
- Ninguna puerta extra por SWAP (puertas transpiladas = lógicas).
- En el simulador con el modelo de ruido de `ibm_marrakesh` salía 0,44 %:
  el hardware real es algo peor que su modelo de calibración.

## Predicción para el piloto (7×7 = 49 qubits, profundidad 16, 336 puertas)

| Supuesto | XEB a 49 qubits | Amplitudes a verificar | Portátil (RTX 3060) |
|---|---|---|---|
| Error medido hoy en Heron (0,64 %) | ~0,08 | ~3.600 | ~11 h |
| Error deducido del preprint de Nighthawk (~0,51 %) | ~0,12 | ~1.700 | ~5 h |
| Optimista (0,35 %) | ~0,23 | ~500 | ~1,5 h |

El modelo de `spoofing_cost_curve.py` predecía 0,13. Con datos medidos el
rango es 0,08–0,12: el piloto de 49 qubits sigue siendo verificable en un
portátil (horas) y con GPU en la nube en mucho menos. El riesgo principal
del piloto no es el XEB, sino la latencia de la cola (el cronómetro) y la
fuerza del adversario (ver `docs/ESTADO.md`).

```bash
python spoofing_cost/xeb_native/xeb_native.py --simulator
python spoofing_cost/xeb_native/xeb_native.py --backend ibm_marrakesh   # gasta ~12 s de cuota
```
