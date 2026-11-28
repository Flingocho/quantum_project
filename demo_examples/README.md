# Ejemplos de ataque y defensa con semillas de hardware real

Nueve ejemplos del flujo de la demo (atacar una foto para que el modelo
la confunda con otra identidad, y defenderla con randomized smoothing),
cada uno con una semilla de hardware real distinta del lote D23+D24 del
2026-11-28, consumida y auditada. Las 9 auditorías pasan contra Rekor de
producción.

![Ejemplos](examples.png)

```bash
./.venv/bin/python3 demo_examples/run_examples.py   # consume 9 semillas reales: irreversible
./.venv/bin/python3 demo_examples/plot_examples.py  # rehace la figura sin consumir nada
```

## Cómo se eligieron

Con una regla fijada antes de ejecutar, para no quedarse con los que
salen bien: primera foto de las identidades 0, 4, 9, 14, 19, 24, 29, 34 y
39; el ataque intenta que el modelo vea la identidad (origen + 13) mod 40.
Parámetros = los de la demo por defecto: ataque PGD con ε = 0,02 y 50
pasos; defensa con σ = 0,045 y 200 copias. Se documentan los 9.

## Resultados

| Origen → finge | Sin defensa | Con smoothing (votos) | Resultado |
|---|---|---|---|
| #0 → #13 | #13 | #0 (147/200) | defensa exitosa |
| #4 → #17 | #17 | #17 (124/200) | el ataque sobrevive |
| #9 → #22 | #22 | #9 (168/200) | defensa exitosa |
| #14 → #27 | #27 | #14 (173/200) | defensa exitosa |
| #19 → #32 | #32 | #32 (132/200) | el ataque sobrevive |
| #24 → #37 | #37 | #25 (77/200) | gana una tercera identidad |
| #29 → #2 | #2 | #2 (104/200) | el ataque sobrevive |
| #34 → #7 | #7 | #34 (200/200) | defensa exitosa |
| #39 → #12 | #12 | #12 (154/200) | el ataque sobrevive |

- **El ataque engaña al modelo sin defensa en los 9 casos.**
- **La defensa recupera la identidad correcta en 4 de 9.** El barrido
  anterior (`hardware_comparison/`, 20 parejas aleatorias, mismos
  parámetros) dio entre el 70% y el 75%. Con 9 casos y otro entrenamiento
  del modelo, la diferencia entra en lo que puede variar: lo honesto es
  decir que, con estos parámetros, **la defensa funciona entre la mitad y
  tres cuartas partes de las veces**.
- Encaja con lo ya documentado: el radio certificado (≈ 0,09) es menor que
  la distancia del ataque (≈ 1,0), así que no hay garantía formal y el
  voto empírico depende de cada foto. Subir σ ayuda en unos casos y rompe
  la clasificación de fotos limpias en otros (la ventana útil es estrecha,
  ver la ayuda del deslizador de σ en la interfaz).

## Por qué falla la defensa

La fuente del ruido no influye: con semillas clásicas pasa lo mismo (en
el barrido anterior, semillas cuánticas y de Qiskit dieron el mismo 15/20).

**La garantía no cubre este ataque.** Randomized smoothing solo garantiza
que la respuesta no cambia si la perturbación es menor que su radio
certificado, que crece con σ. El ataque cambia cada píxel como mucho 0,02;
sobre 4096 píxeles eso suma una perturbación L2 de ~1,0-1,2. Con σ = 0,045
el radio máximo posible es ~0,14 (con un voto casi unánime), y el de la
demo ~0,09: la garantía cubre unas diez veces menos de lo que mueve el
ataque.

**Cuando funciona, es por la fragilidad del ataque.** El PGD se optimiza
contra el modelo sin ruido y lleva la foto a una zona estrecha donde el
modelo se equivoca. El ruido de cada copia es mucho mayor que la
perturbación y suele sacarla de esa zona. Si la zona es amplia (objetivo
parecido a la identidad original, o foto cerca de una frontera), el ataque
sobrevive. Por eso depende de cada foto.

**Lo inherente al método:**
- El compromiso entre ruido y precisión: cubrir una perturbación de ~1,2
  pediría σ ≈ 0,4-0,5, y con tanto ruido un modelo entrenado con fotos
  limpias deja de reconocer caras.
- Ni con el mejor entrenamiento acierta siempre: en la literatura, sobre
  ImageNet, la precisión certificada a radio 1 va de ~37% (Cohen et al.,
  2019) a algo más de la mitad con métodos posteriores.

**Lo propio de esta demo (mejorable):**
- El modelo no está entrenado con ruido, lo que obliga a un σ bajo. El
  reentrenamiento con ruido ya hecho llegó a σ = 0,25 y radio 0,57, pero
  falla 36 de 400 fotos limpias y se dejó fuera de la demo a propósito.
- Dataset diminuto: 40 identidades, 224 fotos de entrenamiento.
- Ataque acotado píxel a píxel (L∞) frente a un certificado de distancia
  total (L2), lo que penaliza a imágenes con muchos píxeles.

**Abstenerse cuando el voto está reñido** convierte parte de los errores
en "no decido" (revisión humana en un control de fronteras). Con un umbral
del 60% de los votos, estos 9 ejemplos darían 4 aciertos, 2 abstenciones
(#24 y #29) y 3 errores (#4, #19 y #39, donde el ataque gana con votos de
sobra). Reduce los errores, no los elimina.

## Para la demo de mañana

- **La interfaz entrena el modelo sin semilla fija.** El modelo de la demo
  en directo no es exactamente el de estos ejemplos: una pareja que aquí
  funciona podría no funcionar en directo. Antes del pitch, probad en
  **modo Ensayo** (no gasta semillas) la foto y la identidad objetivo que
  vayáis a usar, y quedaos con una que funcione en ese modelo.
- **No digáis que la defensa funciona siempre.** Si preguntan: "con estos
  parámetros, entre la mitad y tres cuartas partes de las veces; el
  certificado formal no cubre este ataque".
- Esta figura sirve de diapositiva honesta: enseña aciertos y fallos.

## Auditoría

Cada ejemplo guarda en `results.json` su `seed_id`, el `job_id` de IBM, el
índice en Rekor de producción y el resultado de la auditoría (12/12 en
los 9). Las exportaciones completas de cada semilla están en
`seed_pool/auditorias/` y se pueden verificar con
`verify_seed.py seed_pool/auditorias/<seed_id>.json`. Quedan 20 semillas
en la reserva.
