# Reserva de semillas validadas por XEB para la demo en vivo

Esta carpeta genera y documenta una **reserva real** de semillas
validadas por XEB desde hardware de IBM, guardada en la reserva cifrada de
consumo único que ya define `seed_management/store.py` (D5/D12 en
`../DECISIONS.md`, reglas no negociables en `../AGENTS.md`).

## Por qué existe esto, aparte de `hardware_comparison/`

`hardware_comparison/` es un experimento de análisis — genera semillas
para medirlas y compararlas, y las documenta sin volver a poder
consumirlas (solo queda su sha256, nunca los bits). Esta carpeta es
distinta: genera semillas **operativas**, pensadas para consumirse de
verdad — durante ensayos de la demo o en el pitch en vivo — sin
necesitar una llamada de red a IBM Quantum Platform ni depender de la
cola real en el momento de presentar. Es la aplicación práctica del
propio diseño del proyecto (D5): validar semillas de antemano,
guardarlas cifradas, consumir una a la vez.

## Estado actual de la reserva (2026-09-28) — quinta corrida

`generate_pool.py` combina, desde D19, cada semilla con una ronda de
drand y con el hash de Bitcoin (`SHA-512(counts_cuánticos ‖
ronda_de_drand ‖ hash_de_bitcoin)`), en el orden corregido por D20
(circuito ejecutado antes de pedir drand — ver el razonamiento completo
en la cabecera del script). Las cuatro corridas anteriores (ver
"Historial" más abajo) tuvieron problemas distintos, cada uno corregido
antes de seguir: la primera no tenía `job_id`/timestamp ni intentos
fijos (D18); la tercera combinaba con drand pero en el orden vulnerable
(D20); la cuarta, ya con el orden corregido, dio 0 validaciones. Esta
quinta corrida es la que queda en la reserva.

| | |
|---|---|
| Intentos (fijos, comprometidos antes de empezar) | 4 |
| Validadas | **3/4** |
| Rango de XEB | 0.619 – 0.687 |
| Backend | `ibm_marrakesh` (elegido a mano, no automáticamente — ver "Historial") |
| Fuentes combinadas por semilla | medición cuántica + ronda de drand + hash de Bitcoin, orden corregido (D20) |

## Cuota real — corregida (ver por qué más abajo)

**75.0 segundos**, verificados con precisión contra la API de
facturación de IBM (`job.metrics()['usage']['qpu_charge_time_seconds']`
por cada `job_id`) sobre los 25 trabajos de las corridas segunda a
quinta (todas ya con `job_id` registrado). Más una estimación de ~36s
(mismo orden de magnitud, ~3s/trabajo) para los 12 trabajos de la
primera corrida y de `hardware_comparison/`, anteriores a esa captura.
**Total: del orden de 110s de los 600s disponibles (~18%)** — muy por
debajo de las cifras citadas en versiones anteriores de este documento.

**Por qué las cifras anteriores estaban mal**: este proyecto medía el
tiempo transcurrido entre enviar un job y recibir su resultado
(`time.perf_counter()` alrededor de la llamada bloqueante), que incluye
el tiempo de cola. IBM no descuenta el tiempo de cola del presupuesto de
10 minutos, solo el tiempo de ejecución real en el procesador. Un job
concreto de la quinta corrida, medido por el script en 2074.6 segundos
de "tiempo transcurrido" (~35 minutos, por una cola de `ibm_marrakesh`
más cargada de lo normal ese momento), facturó exactamente **3
segundos** reales. El error se detectó al revisar ese caso extremo, no
se asumió que las cifras anteriores fueran correctas.

## Historial completo — cinco corridas, cuatro problemas distintos corregidos

**1ª corrida** (mañana): 10/10 validaron contra `ibm_marrakesh`, XEB
0.793-0.891 — proceso original, sin `job_id`/timestamp ni intentos
fijos. Una revisión externa señaló dos huecos (D18): XEB falsificable
sin registro de qué trabajo se ejecutó y cuándo; reintentos silenciosos
hasta conseguir un número objetivo de semillas, indistinguible de
selección retrospectiva favorable.

**2ª corrida** (tarde, proceso ya corregido, antes de D19): 5 intentos
fijos contra `ibm_kingston` (cola más corta ese momento) — **0/5**. XEB
0.356-0.457 las cinco veces (mismo circuito exacto). Latencia
bloque→envío: 2.96-5.47s.

**3ª corrida** (esa misma tarde, D19 ya implementado): 8 intentos fijos
contra `ibm_marrakesh`, combinando drand — **7/8** validaron, XEB
0.50-0.72. Se detectó después que el orden de combinación (drand pedido
antes de ejecutar el circuito) era vulnerable — el operador controla de
hecho los counts a esta escala (D18), así que podría haber fabricado
counts a conveniencia tras ver drand y Bitcoin. Estas 7 semillas se
borraron (D20).

**4ª corrida** (con el orden ya corregido): 8 intentos fijos, backend
elegido automáticamente por menor cola — resultó ser `ibm_kingston` de
nuevo — **0/8**. XEB 0.18-0.22 las ocho veces, peor incluso que la 2ª
corrida contra el mismo backend. `ibm_kingston` falló **13 de 13**
intentos en total ese día.

**5ª corrida** (la que queda en la reserva): dado el historial de
`ibm_kingston`, se dirigió deliberadamente el intento contra
`ibm_marrakesh` — decisión declarada explícitamente, hecha antes de ver
el resultado de cada intento, no una selección retrospectiva de
backends (misma disciplina que la política de intentos fijos aplica a
las semillas). 4 intentos fijos — **3/4** validaron, XEB 0.62-0.69.

`generation_log.json` conserva el registro completo de las cinco
corridas (todos los rechazos incluidos) — nunca se recorta, aunque las
semillas de corridas anteriores ya no estén en la reserva.

## Cómo se guardan

`seed_management.store.SeedStore` — cifrado en reposo (Fernet), consumo
de una sola vez (`SeedAlreadyConsumedError` si se intenta reutilizar
una ya gastada). Ubicación por defecto: `seed_management/.seed_store/`
(un `.enc` por semilla), clave en `seed_management/.seed_store_key`
(generada automáticamente si no existe) — ambos en `.gitignore`, nunca
se suben al repositorio. **No se exponen los 512 bits de ninguna
semilla en ningún fichero de este repo** — ni siquiera aquí; solo su
metadata (id, XEB, backend, qubits, profundidad, fecha, fuentes
combinadas), que es lo que devuelve `SeedStore.list_metadata()` sin
descifrar los bits.

## Estado de la integración con la demo — IMPORTANTE, todavía no está conectado

Esta reserva existe y tiene semillas listas para consumir, pero
**`ui/app.py` todavía no las usa** — hoy sigue creando un `HmacDrbg`
nuevo por acción dentro de la interfaz (ver la misma nota ya presente en
`../modules/drbg_seeds.md`: "`ManagedDrbg` todavía no está enganchado en
`ui/app.py`"). Conectar la demo a esta reserva (leer con
`SeedStore().consume(seed_id)` en vez de generar sobre la marcha) es un
cambio de la interfaz en sí, deliberadamente no hecho todavía —
decisión pendiente de decidir con el usuario, no asumida aquí.

## Cómo generar más

```
./.venv/bin/python3 seed_pool/generate_pool.py
```

`NUM_ATTEMPTS` configurable al principio del archivo — número FIJO de
intentos, decidido antes de lanzar, nunca ajustado según cuántos
validen (ver "Historial" arriba para el motivo). Cada intento queda en
`generation_log.json` de forma permanente, acepte o no. Requiere
conexión tanto a IBM Quantum Platform como a la API pública de drand
(`api.drand.sh`) — si drand no responde *después* de ejecutar el
circuito (el orden correcto — ver D20), el intento se pierde pero queda
igualmente registrado, no se genera una semilla combinada a medias en
silencio. `pick_backend_name()` elige automáticamente el backend con
menos cola — no mira su fidelidad reciente (ver la 4ª y 5ª corrida del
historial); dirigir manualmente el backend, como en la 5ª corrida, es
una intervención deliberada y declarada, no el comportamiento por
defecto del script.

## Cómo consumir una semilla de la reserva (manualmente, por ahora)

```python
from seed_management.store import SeedStore

store = SeedStore()
metadata = [m for m in store.list_metadata() if not m["consumed"]]
seed_id = metadata[0]["id"]
bits = store.consume(seed_id)  # marca como gastada, no se puede repetir
```

`bits` son los 512 bits (64 bytes) que siembran un `HmacDrbg` — a partir
de ahí, el resto del pipeline (Bloque 2/3) es idéntico a como ya
funciona hoy en `ui/app.py`.
