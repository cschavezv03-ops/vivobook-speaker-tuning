# Base acústica y fuentes

Qué valor viene de dónde, y qué se decidió aquí.

## Valores tomados del ajuste de Dolby

Curva de los altavoces, umbrales del regulador y del compresor, refuerzo de volumen,
curvas del ecualizador inteligente, objetivo de −20 dB del nivelador, ángulo de los
altavoces (±10°), refuerzo envolvente y qué efectos lleva cada perfil.

El formato no está documentado por Dolby. Las unidades (1/16 dB, pendientes Q15) y
las escalas de intensidad (0-16, y 0-10 en el nivelador) son una interpretación.
«Personalizado» parte de `personalize_user1`. Música es el perfil inicial, como en
Windows según [ASUS](https://www.asus.com/us/support/faq/1042583/).

## Sonido envolvente

- **Cabeza:** modelo esférico de Brown y Duda, *A structural model for binaural sound
  synthesis* (IEEE Trans. Speech and Audio Processing, 1998). Se comparó con las
  mediciones MIT KEMAR de [libmysofa](https://github.com/hoene/libmysofa): reproduce
  la tendencia de la diferencia de nivel y de tiempo entre oídos, con errores típicos
  de unos pocos dB. No modela el pabellón auditivo, así que delante y detrás se
  distinguen peor que con una medición propia.
- **Altavoces:** cancelación de diafonía en suma y diferencia (Cooper y Bauck, *Prospects
  for Transaural Recording*, JAES, 1989). Se desvanece por debajo de 400 Hz, donde
  los altavoces no tienen margen, y se reduce por encima de 7 kHz, donde un pequeño
  movimiento de cabeza la rompe. La diferencia se limita a +8 dB.
- **El centro no se toca:** las ganancias son relativas a él, de modo que las voces
  conservan el timbre y una fuente mono sale idéntica.
- Posiciones de ±30° y ±110° como en ITU-R BS.775; ±145° para los traseros de 7.1.
- **Altavoces externos:** se suponen a ±15°, como los de un monitor o televisor.
- Intensidad inicial del 70 %: decisión propia.

## Voces, volumen y oído

- **Diálogos:** hasta +9 dB entre 1 y 4 kHz, donde se concentra la inteligibilidad
  del habla, y solo mientras domina el centro de la imagen.
- **Volumen uniforme:** sonoridad con ponderación K aproximada por bandas, según
  [ITU-R BS.1770](https://www.itu.int/rec/R-REC-BS.1770). No eleva el silencio.
- **Volumen bajo:** curvas isofónicas ISO 226:2003, con la tabla de
  [IoSR (Universidad de Surrey)](https://github.com/IoSR-Surrey/MatlabToolbox).
  Supone 75 fonios a volumen máximo; no se ha medido el nivel real del portátil.
- **Auriculares:** sin el refuerzo de +6 dB. No se corrige la respuesta de cada modelo.
  La
  [OMS](https://www.who.int/news-room/questions-and-answers/item/deafness-and-hearing-loss-safe-listening)
  aconseja no pasar del 60 % del volumen y no superar 80 dB durante 40 horas semanales.

## Lo que no se imita

Virtualización de altura, clasificación automática del contenido del perfil Dinámico y
graves virtuales (el ajuste de este modelo los lleva desactivados).

## Ajuste neutro

Se usa cuando no hay ajuste del fabricante. Está en `vivobook_sound/neutral.py` y sus
valores son decisiones propias, no tomadas de los archivos de Dolby:

- **Altavoces internos:** sin corrección, aumento de volumen, compresor ni regulador.
  Solo actúa el limitador de picos.
- **Ecualizador inteligente:** «Equilibrado» busca un nivel parejo hasta 4 kHz y luego
  una caída gradual, como la de la música grabada. «Detallado» y «Cálido» lo inclinan
  hacia los agudos o los graves. Actúa al 50 %.
- **Perfiles:** qué efectos lleva cada uno y con qué intensidad. No se han comparado
  con mediciones ni con pruebas de escucha.
