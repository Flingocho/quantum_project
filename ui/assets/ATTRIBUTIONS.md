# Procedencia de las imágenes

Excepción puntual y deliberada a la norma general del proyecto de "sin
imágenes de terceros" (ver D16 en `docs/DECISIONS.md`), solo para la
pestaña Introducción de `ui/app.py` — decisión explícita del usuario.
Todas se extrajeron directamente de los PDFs oficiales de cada paper
(`pdfimages`, sin recompresión ni capturas de pantalla), no de una
búsqueda de imágenes genérica.

## `panda_clean.png` / `panda_noise.png` / `panda_adversarial.png`

Goodfellow, I. J., Shlens, J., & Szegedy, C. (2014). *Explaining and
Harnessing Adversarial Examples*. ICLR 2015. Figura 1.
<https://arxiv.org/abs/1412.6572>

Las tres imágenes son la ecuación completa de la Figura 1:
`panda_clean.png` es `x` ("panda", 57.7% confianza), `panda_noise.png`
es `sign(∇ₓJ(θ,x,y))` (el patrón de ruido, clasificado por separado como
"nematode" con 8.2% confianza), y `panda_adversarial.png` es
`x + ε·sign(∇ₓJ)` ("gibbon", 99.3% confianza) — visualmente idéntica a
`panda_clean.png` a propósito, esa es la tesis del paper. No se cita la
licencia original de la fotografía del panda en el paper; se reproduce
bajo el mismo criterio estándar de comentario académico/educativo que el
propio paper.

## `stop_sign_real.png` / `stop_sign_perturbed.png`

Eykholt, K. et al. (2018). *Robust Physical-World Attacks on Deep
Learning Visual Classification*. CVPR 2018. Figura 1.
<https://openaccess.thecvf.com/content_cvpr_2018/papers/Eykholt_Robust_Physical-World_Attacks_CVPR_2018_paper.pdf>

`stop_sign_real.png`: graffiti real en una señal de STOP (foto de los
autores, ilustra que el patrón no llama la atención humana).
`stop_sign_perturbed.png`: su perturbación física (pegatinas) aplicada a
una señal de STOP real — el par que el propio paper usa para argumentar
que "si estos patrones aleatorios fueran perturbaciones adversarias,
podrían tener consecuencias graves sin levantar sospecha".

## `glasses_attacker.png` / `glasses_target_milla_jovovich.png`

Sharif, M., Bhagavatula, S., Bauer, L., & Reiter, M. K. (2016).
*Accessorize to a Crime: Real and Stealthy Attacks on State-of-the-Art
Face Recognition*. CCS 2016. Figura 4(b).
<https://dl.acm.org/doi/10.1145/2976749.2978392>

`glasses_attacker.png`: SA (Lujo Bauer, coautor del paper) con las gafas
adversarias impresas — 87.87% de éxito de impersonación (Sección 5.2 y
Tabla 2 del paper).
`glasses_target_milla_jovovich.png`: foto objetivo de la impersonación,
**por Georges Biard, licencia CC BY-SA, recortada del original citado
por el propio paper** (`https://goo.gl/GlsWlC`) — la única de las seis
imágenes con licencia explícita y verificable, el resto se reproducen
bajo comentario académico igual que en la publicación original.

## `gibbon_target.jpg`

No es la imagen del paper de Goodfellow et al. (esa es visualmente
idéntica al panda, ver arriba — ese es su punto). Foto real de un
gibbón para el reveal interactivo de la Introducción (storytelling: "la
IA ahora ve un gibón", no una reproducción literal del paper).

Zoosnow (fotógrafo), *Lar gibbon*, licencia CC0 1.0 (dominio público).
<https://commons.wikimedia.org/wiki/File:Lar-gibbon-2007095_1280.jpg>

## `speed_limit_45_target.png`

Tampoco es del paper de Eykholt et al. (su ataque hace que el
clasificador *lea* "límite 45" sobre la señal de STOP real, no muestra
una señal distinta). Señal oficial estándar MUTCD (sign R2-5b),
rasterizada desde el SVG original a 601×751.

Ltljltlj, *Speed Limit 45 sign*, dominio público (especificación FHWA
MUTCD 2004).
<https://commons.wikimedia.org/wiki/File:Speed_Limit_45_sign.svg>

## Notas sobre estas dos últimas

A diferencia de las 6 imágenes anteriores (que sí son el material
original citado directamente por cada paper), `gibbon_target.jpg` y
`speed_limit_45_target.png` son licencia libre de terceros pero NO
proceden de los papers — se usan para el "reveal" dramático de la
Introducción (mostrar visualmente qué cree ver el sistema tras el
ataque), no como evidencia académica. El texto de la app no debe dar a
entender que son fotos de los experimentos originales.

Uso limitado al contexto de este hackathon/proyecto de investigación —
ver D16 en `docs/DECISIONS.md` antes de reutilizar estas imágenes fuera de
ese contexto (p. ej. si el proyecto se oficializa más allá).
