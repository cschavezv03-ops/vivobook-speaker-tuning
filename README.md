# Vivobook Sound

Panel de sonido para portátiles con Fedora: perfiles, ecualizador y sonido envolvente.
No necesita Windows. Cuando está disponible, aprovecha el ajuste de altavoces que usa
allí Dolby Atmos.

![Ventana principal](docs/ventana.png)

Desarrollado y probado en un ASUS Vivobook S 16 M3607HA (Realtek ALC256,
subsistema `1043:3241`) con Fedora 45, PipeWire 1.6, WirePlumber 0.5 y GNOME.

## Qué ofrece

- **Seis perfiles:** Dinámico, Película, Música, Juego, Voz y Personalizado. Parten
  del ajuste de Dolby de tu modelo, si está, o de uno propio, y recuerdan tus cambios.
- **Ecualizador:** inteligente (Detallado, Equilibrado, Cálido) y manual de 10 bandas.
- **Efectos:** sonido envolvente, realce de diálogos y volumen uniforme.
- **Películas y juegos 5.1/7.1:** cada canal se sitúa alrededor de ti.
- **Cualquier salida:** altavoces del portátil, auriculares con cable, Bluetooth, USB
  (también adaptadores de 2,4 GHz) y HDMI. El cambio es automático.
- **Se adapta a cada GNOME:** tema claro u oscuro, color de énfasis, contraste alto,
  tamaño del texto, iconos, botones de la ventana y animaciones del sistema.
- **Cinco idiomas:** inglés, español, portugués, francés y alemán, según el del
  sistema. Con cualquier otro se usa el inglés.

Los efectos de ventana (abrir, minimizar, mover) los aplica GNOME con las extensiones
que tenga cada equipo; la app no los imita ni depende de ninguna. Dentro usa las
animaciones de libadwaita y respeta «reducir movimiento» y las animaciones apagadas.

## Salidas

| Salida | Se trata como | Qué recibe |
| --- | --- | --- |
| Altavoces del portátil | Altavoces internos | Todo; con el ajuste del fabricante, también su corrección y protección |
| Cable, Bluetooth, USB | Auriculares | Perfil, ecualizador, efectos y envolvente binaural |
| Altavoz Bluetooth o USB que se identifica como tal, HDMI estéreo | Altavoces externos | Lo mismo, con envolvente para altavoces |
| Llamadas por Bluetooth, HDMI o USB multicanal | Sin cambios | El sonido original |

La corrección de los altavoces internos no se aplica a ninguna otra salida. Muchos
adaptadores USB no dicen qué son: si la app se equivoca, cámbialo en **Tipo de
salida**. La elección se recuerda para cada dispositivo.

## Qué no es

No es Dolby Atmos ni contiene código de Dolby. Con el ajuste del fabricante, los
valores son los de Dolby; los algoritmos son propios, así que el resultado se parece al de Windows, pero
no es idéntico. No se ha comparado con micrófono. Los objetos y la altura de una
pista Atmos no se decodifican: se usa su base 5.1 o 7.1.

## Instalación

```bash
sudo dnf install gcc make pulseaudio-utils python3-gobject libadwaita 7zip
./install.sh
```

Hace falta libadwaita 1.7 o posterior (Fedora 42). El instalador no usa `sudo`.

**En el Vivobook S 16 M3607HA** descarga de asus.com el paquete de audio de ese modelo
(8 MB, requiere `7zip`), comprueba su huella y copia solo el ajuste de los altavoces.
No ejecuta nada del paquete ni necesita Windows.

**En otros modelos sin Windows** se instala con un ajuste neutro propio. Auriculares, Bluetooth, USB y
HDMI reciben todo el procesado. Los altavoces internos también, salvo la corrección y
el aumento de volumen de cada modelo: sin conocer sus límites podrían distorsionar.

**En otros modelos con una partición de Windows** la monta en solo lectura, copia el ajuste del modelo y
la desmonta; GNOME puede pedir la contraseña. Con BitLocker, desbloquéala antes y usa
`./install.sh --windows RUTA`. También acepta `--xml ARCHIVO`.

Después, abre **Vivobook Sound** desde el menú de aplicaciones.

`./uninstall.sh` lo quita todo menos tus ajustes, que quedan en
`~/.config/vivobook-speaker-tuning`.

## Terminal

```bash
speaker-tuning on
speaker-tuning off
speaker-tuning profile movie
speaker-tuning status
```

Para comparar con justicia, iguala el volumen: lo más fuerte suele parecer mejor.

## Cómo está hecho

| Parte | Función |
| --- | --- |
| `src/speaker_tuning.c` | Procesador LADSPA: 7.1 de entrada, estéreo de salida, 26 ms, cerca del 1 % de un núcleo |
| `vivobook_sound/tuning.py`, `neutral.py` | Lee el XML de Dolby; ajuste neutro propio |
| `vivobook_sound/engine.py` | Ajustes, configuración del filtro y cambios en vivo |
| `vivobook_sound/app.py`, `motion.py` | Interfaz GTK 4 / libadwaita y animaciones |
| `vivobook_sound/i18n.py`, `locale/*.po` | Idiomas; para añadir uno, basta otro archivo `.po` |
| `wireplumber/speaker-tuning.lua` | Reconoce la salida en uso y mueve el filtro hasta ella |
| `tools/fetch-tuning.sh`, `find-tuning.sh` | Obtiene el ajuste de asus.com o de Windows |

El filtro corre en `filter-chain.service`, aparte del servidor de audio: si falla, el
sonido sigue sin él. La base acústica y las fuentes están en
[docs/audio.md](docs/audio.md).

## Pruebas y diagnóstico

```bash
make test
python3 tests/screenshot.py CARPETA
python3 tests/motion_check.py     # animaciones
python3 tests/ui_check.py         # idiomas, tamaños de texto y anchos
python3 tests/outputs_check.py    # tipos de salida; corta el sonido unos segundos
journalctl --user -u filter-chain -u wireplumber -b
```

Las pruebas necesitan `python3-numpy`.

## Licencia

MIT. Los XML de Dolby son propietarios: no se incluyen y `.gitignore` los excluye.
Cada equipo obtiene el suyo de ASUS o de su propio Windows.
