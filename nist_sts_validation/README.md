# Validación NIST SP 800-22 (STS) del DRBG — corrida completa documentada

Esta carpeta documenta **una ejecución real y completa** de la NIST
Statistical Test Suite (el software oficial de NIST, no una
reimplementación propia) sobre el ruido expandido por el DRBG del
Bloque 2, sembrado con una semilla validada por XEB real del Bloque 1. No se
recalcula en vivo dentro de la app — se corre offline (aquí, o de nuevo
con hardware real, ver más abajo) y se deja el resultado íntegro
archivado aquí; la webapp (Bloque 2) solo *muestra* lo que hay en esta
carpeta (ver docs/historial/TASKS.md / `docs/modules/drbg_seeds.md`, que referenciaban esto
como pendiente).

## Qué es exactamente lo que se corrió

**NIST SP 800-22 Rev. 1a**, "A Statistical Test Suite for Random and
Pseudorandom Number Generators for Cryptographic Applications" — 15
tests estadísticos que, sobre un stream de bits, calculan un p-valor
bajo la hipótesis nula "esto no tiene un patrón detectable". Es el
software de referencia (`sts-2.1.2`) descargado directamente de
`csrc.nist.gov` y compilado sin modificaciones — el mismo binario que
usaría cualquier laboratorio para esto, no un port ni una aproximación.

Importante para el framing (ver D7 en `docs/DECISIONS.md`): pasar esta suite
**no demuestra "aleatoriedad perfecta"** — ningún test estadístico
puede demostrar eso. Demuestra que no se detectó ningún patrón de los
15 que NIST considera relevantes para uso criptográfico. Es evidencia
de calidad del generador, coherente con el resto del framing del
proyecto (auditabilidad, no una garantía matemática superior).

## La cadena completa, de principio a fin

1. **Semilla del circuito**: hash del bloque de Bitcoin **#967282**
   (`0000000000000000000163bbb5f4f7761b2bb12a0f777540f7c3d07dec1c1171`)
   — el mismo mecanismo auditable del Bloque 1 de la app, no un valor
   elegido a mano.
2. **Circuito RCS**: 12 qubits, profundidad 20, 4000 shots, `AerSimulator`
   — mismo código (`rcs_xeb/experiment.py`) que usa la interfaz.
3. **XEB score**: 1.047 (dentro del rango válido `[0.5, 1.5]`).
4. **Semilla validada por XEB**: 512 bits, extraída con SHA-512 sobre los
   bitstrings observados (`seed_management/extraction.py`), exactamente
   igual que en el Bloque 2 de la app.
5. **Expansión con HMAC_DRBG** (`seed_management/drbg.py`, sin cambios):
   12.500.000 bytes = 100 secuencias de 1.000.000 de bits — la
   configuración estándar que recomienda la documentación de NIST SP
   800-22 para el análisis de proporción de secuencias que pasan +
   uniformidad de p-valores ("segundo nivel").
6. **NIST STS** sobre esos 12.5 MB: los 15 tests, sin excluir ninguno.

Ver `generate_seed_and_noise.py` para el código exacto de los pasos 1-5
(reproducible, aunque no bit-a-bit — usa el bloque de Bitcoin más
reciente en el momento de ejecutarlo, por diseño).

## Resultado — resumen

Los 15 tests dentro del rango aceptable. NIST considera aceptable una
proporción de secuencias que pasan ≥ **96/100** (≥ **52/55** para
Random Excursions Variant, que usa menos secuencias porque no todas las
100 tienen suficientes cruces por cero — normal y esperado, no un
fallo) y un p-valor de uniformidad > 0.0001:

| Test | Secuencias que pasan | % | p-valor de uniformidad (mínimo) |
|---|---|---|---|
| Frequency | 99/100 | 99.0% | 0.304126 |
| BlockFrequency | 99/100 | 99.0% | 0.015598 |
| CumulativeSums (fwd+rev) | 199/200 | 99.5% | 0.779188 |
| Runs | 100/100 | 100.0% | 0.911413 |
| LongestRun | 98/100 | 98.0% | 0.383827 |
| Rank | 99/100 | 99.0% | 0.657933 |
| FFT (Spectral) | 99/100 | 99.0% | 0.026948 |
| NonOverlappingTemplate (148 plantillas) | 14649/14800 | 99.0% | 0.019188 |
| OverlappingTemplate | 98/100 | 98.0% | 0.191687 |
| Universal | 97/100 | 97.0% | 0.816537 |
| ApproximateEntropy | 100/100 | 100.0% | 0.062821 |
| RandomExcursions (8 estados) | 435/440 | 98.9% | 0.021999 |
| RandomExcursionsVariant (18 estados) | 978/990 | 98.8% | 0.012650 |
| Serial (2 estadísticos) | 198/200 | 99.0% | 0.304126 |
| LinearComplexity | 99/100 | 99.0% | 0.401199 |

**Los 15/15 tests pasan.** Informe íntegro sin editar en
`finalAnalysisReport.txt` (208 líneas — incluye el detalle por cada una
de las 100 secuencias, no solo el resumen de arriba).

## Ficheros de esta carpeta

- `README.md` — este documento.
- `metadata.json` — procedencia completa (fuente de la semilla del
  circuito, parámetros, XEB score, backend usado — simulador u hardware
  real, id de la semilla validada por XEB). **La webapp lee este fichero
  directamente** (Bloque 2, sección "Validación NIST STS") — si se
  actualiza (por ejemplo, tras correr esto con hardware real durante el
  hackathon), la webapp refleja el resultado nuevo sin tocar código.
- `finalAnalysisReport.txt` — salida cruda de `assess` de NIST STS, sin
  editar. También leído directamente por la webapp.
- `drbg_output.sha256` — SHA-256 del fichero que efectivamente se
  sometió a NIST STS (el binario en sí no se incluye en el repo por
  tamaño; el hash permite verificar cualquier copia).
- `generate_seed_and_noise.py` — script que ejecuta el circuito,
  valida la semilla y expande el DRBG (pasos 1-5 de arriba). Soporta
  simulador (por defecto) o hardware real de IBM vía `--real-backend`.
- `run_assess.sh` — automatiza el menú interactivo de `assess` y copia
  el informe + metadata resultantes a esta carpeta.

## Cómo reproducirlo (con simulador)

1. Descargar y compilar el software oficial (una sola vez):
   ```
   curl -L -o sts-2_1_2.zip \
     https://csrc.nist.gov/CSRC/media/Projects/Random-Bit-Generation/documents/sts-2_1_2.zip
   unzip sts-2_1_2.zip && cd sts-2.1.2/sts-2.1.2 && make
   ```
   (deja un binario `assess` en ese directorio — apúntalo desde
   `run_assess.sh` en el paso 3).
2. Generar los datos (desde la raíz del repo, venv activado):
   ```
   python nist_sts_validation/generate_seed_and_noise.py
   ```
   Escribe `nist_sts_validation/output/drbg_output.bin` (12.5 MB por
   defecto) y `output/metadata.json`.
3. Correr NIST STS y publicar el resultado en esta carpeta:
   ```
   cd nist_sts_validation
   ./run_assess.sh /ruta/a/sts-2.1.2/sts-2.1.2/assess \
       output/drbg_output.bin 1000000 100
   ```
   Esto sobrescribe `finalAnalysisReport.txt`, `metadata.json` y
   `drbg_output.sha256` en esta carpeta con el resultado nuevo.

No reproduce bit-a-bit el `drbg_output.bin` original (el paso 2 usa por
defecto un bloque de Bitcoin distinto cada vez — por diseño, ver el
docstring de `generate_seed_and_noise.py`), pero sí reproduce el mismo
procedimiento end-to-end sobre una semilla validada por XEB nueva.

## Cómo correrlo con una semilla de hardware cuántico real (durante el hackathon)

La corrida documentada arriba usa `AerSimulator`. En cuanto haya acceso
a hardware real de IBM durante el hackathon (ver docs/historial/TASKS.md — "Confirmar
qué backend(s) de IBM da acceso el hackathon"), repetir esto con una
semilla validada por XEB de verdad cuántica es directo, sin tocar ningún
código:

1. **Configurar credenciales una vez** (no hardcodear el token — ver
   AGENTS.md):
   ```python
   from qiskit_ibm_runtime import QiskitRuntimeService
   QiskitRuntimeService.save_account(
       channel="ibm_quantum_platform",
       token="<tu token de IBM Quantum Platform>",
       instance="<CRN o nombre de instancia, si aplica>",
       set_as_default=True,
   )
   ```
   Se guarda en `~/.qiskit/qiskit-ibm.json` — a partir de aquí,
   `QiskitRuntimeService()` sin argumentos ya usa esta cuenta (es
   exactamente lo que hace `rcs_xeb/backend.py::get_real_backend`).

2. **Ver qué backends están accesibles** (el nombre exacto — Heron r1/r2,
   Nighthawk, lo que asigne el hackathon — no se sabe hasta tenerlo):
   ```python
   from qiskit_ibm_runtime import QiskitRuntimeService
   for b in QiskitRuntimeService().backends():
       print(b.name, b.num_qubits, b.status().pending_jobs)
   ```

3. **Empezar pequeño antes de comprometerse**: hardware real tiene
   ruido — un circuito con buen XEB en el simulador ideal puede caer
   fuera del rango válido `[0.5, 1.5]` en hardware real si es
   demasiado grande/profundo para el nivel de error del dispositivo.
   Probar primero con parámetros modestos:
   ```
   python nist_sts_validation/generate_seed_and_noise.py \
       --real-backend <nombre_del_backend> \
       --num-qubits 8 --depth 16 --shots 2000
   ```
   Si el XEB score queda fuera de rango, `extract_xeb_validated_seed`
   lanza un error explícito (el script lo captura y lo dice) — bajar
   aún más qubits/profundidad y repetir. Esto consume cola compartida
   del hackathon (D6 en docs/DECISIONS.md) — no lanzar en bucle sin mirar el
   resultado.

4. **Una vez el XEB valida**, repetir con los parámetros que hayan
   funcionado y expandir al volumen completo para NIST STS (por
   defecto ya son 100 secuencias de 10⁶ bits, ajustable con
   `--num-sequences`/`--bits-per-sequence` si el tiempo aprieta):
   ```
   python nist_sts_validation/generate_seed_and_noise.py \
       --real-backend <nombre_del_backend> \
       --num-qubits <los que hayan funcionado> --depth <ídem>
   ```

5. **Correr NIST STS y publicar el resultado** — mismo paso 3 de la
   sección de arriba:
   ```
   ./run_assess.sh /ruta/a/assess output/drbg_output.bin 1000000 100
   ```

6. **La webapp ya lo muestra** — `metadata.json` ahora tiene
   `"is_real_hardware": true` y el nombre real del backend; la sección
   "Validación NIST STS" del Bloque 2 lo refleja automáticamente al
   recargar `streamlit run ui/app.py`, sin ningún cambio de código.

**Plan de respaldo**: si el acceso a hardware real no llega a tiempo o
falla durante el hackathon, la validación por simulador ya documentada
arriba se queda como evidencia válida — nada de esto bloquea el pitch,
solo lo refuerza si sale a tiempo.
