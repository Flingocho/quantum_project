# Entropía de las semillas

¿Cuánta aleatoriedad aporta cada medición del hardware cuántico, y cuánta
llega de verdad a la semilla?

## 1. Las 12 semillas consumidas (`medir_entropia.py`, `resultados.json`)

IBM Heron (`ibm_marrakesh`), 8 qubits, profundidad 16, 2000 mediciones.

| Por medición (máx. 8 bits) | Media |
|---|---|
| Entropía de Shannon | 7,72 bits |
| Entropía mínima (empírica) | 5,62 bits |
| Entropía mínima, NIST SP 800-90B (most common value, 99 %) | 5,14 bits |
| Entropía mínima del circuito ideal | 5,36 bits |

| Por semilla | Entropía mínima |
|---|---|
| Recuento ordenado (lo que hoy entra en el hash) | ~680 bits |
| Secuencia completa de mediciones | ~10.300 bits |

La semilla (512 bits) está llena, pero con poco margen: el hash usa el
recuento y pierde el orden de las mediciones. Además, las 12 semillas solo
usan 2 circuitos distintos (el lote D24 de 30, solo 4): el circuito lo elige
el bloque de Bitcoin, que cambia cada ~10 min.

## 2. Experimento con circuitos nuevos (`experimento_entropia.py`)

14 circuitos distintos con semilla de circuito aleatoria (6 de 8 qubits, 4
de 12 y 4 de 16), 2000 mediciones cada uno, en un solo trabajo con la
secuencia de mediciones (`get_bitstrings()`). `ibm_marrakesh`, trabajo
`dc709hthdvas73bt6he0`, 1 dic 2026. **Facturado: 10 s de cuota.** No genera
semillas ni publica nada en Rekor. Primero se probó en `AerSimulator` (D6).

| Qubits | XEB | Entropía mínima medida (90B) | Ideal | Por ejecución |
|---|---|---|---|---|
| 8 | 0,48–0,96 | 4,8–5,7 bits (media 5,3) | 4,8–5,6 | ~10.600 bits |
| 12 | 0,51–0,65 | 7,0–7,5 bits | 8,5–8,9 | ~14.700 bits |
| 16 | 0,42–0,65 | ~8,1–8,5 bits* | ~11,9 | ≥16.000 bits |

\* Con 2000 mediciones el estimador no puede medir más de ~8–9 bits por
medición: a 16 qubits la entropía real es la del circuito (~12 bits).

## Conclusiones

1. Con circuitos nuevos, a 8 qubits salen los mismos ~5 bits por medición:
   repetir circuitos no falseaba la medida de entropía.
2. La entropía crece con los qubits como predice la teoría; extrapolado,
   ~44 bits por medición con 49 qubits en Nighthawk.
3. Una ejecución de 16 qubits aporta >30 semillas de 512 bits si se usa la
   secuencia de mediciones.
4. Agrupar circuitos en un trabajo es mucho más barato que un trabajo por
   semilla: ~1 $ por circuito en Pay-As-You-Go, céntimos por semilla.

Es entropía bruta (frente a quien no conoce el resultado). La entropía
**certificada** frente a un adversario es menor y está por calcular. Tareas
derivadas: `docs/historial/TASKS.md` → "Siguiente fase".

```bash
python seed_pool/entropia/medir_entropia.py
python seed_pool/entropia/experimento_entropia.py --simulator
python seed_pool/entropia/experimento_entropia.py --backend ibm_marrakesh   # gasta cuota
```
