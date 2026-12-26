**Español** · [English](README.en.md)

# Vivobook Sound

Mejora el sonido de tu portátil en Fedora: perfiles, ecualizador y sonido envolvente
para los altavoces, los auriculares y lo que conectes por Bluetooth, USB o HDMI.
No necesita Windows.

![Ventana principal de Vivobook Sound](docs/ventana.png)

[Instalar](#instalación) · [Usar](#primeros-pasos) ·
[Resolver problemas](#problemas-frecuentes) · [Desinstalar](#actualizar-y-desinstalar)

## ¿Funciona en mi portátil?

Está pensado para cualquier portátil con Fedora y GNOME. Lo que cambia según el modelo
es cuánto mejoran los altavoces internos:

| Tu portátil | Altavoces internos | Auriculares, Bluetooth, USB y HDMI |
| --- | --- | --- |
| ASUS Vivobook S 16 **M3607HA** | Corregidos con el ajuste que ASUS publica para ese modelo | Todo el procesado |
| Otro con chip de audio Realtek, Dolby Atmos y Windows instalado | Corregidos con el ajuste de su Windows | Todo el procesado |
| Cualquier otro | Perfiles, ecualizador y efectos, sin corrección propia del modelo | Todo el procesado |

Solo se ha probado en un M3607HA con Fedora 45. Necesita libadwaita 1.7, así que no
sirve en versiones anteriores a Fedora 42. Si lo usas en otro equipo, cuéntalo en
[Issues](https://github.com/cschavezv03-ops/vivobook-speaker-tuning/issues).

Para saber tu modelo:

```bash
cat /sys/class/dmi/id/board_name
```

## Instalación

**1. Instala lo necesario.** Es el único paso que pide tu contraseña de administrador.

```bash
sudo dnf install git gcc make pulseaudio-utils python3-gobject libadwaita 7zip
```

**2. Descarga el proyecto.**

```bash
git clone https://github.com/cschavezv03-ops/vivobook-speaker-tuning.git
cd vivobook-speaker-tuning
```

**3. Instálalo**, sin `sudo`. El sonido se corta un momento.

```bash
./install.sh
```

Al terminar dice `Installed`. Abre **Vivobook Sound** desde el menú de aplicaciones.
No hace falta reiniciar, y desde entonces se activa solo al iniciar sesión.

<details>
<summary><b>De dónde sale el ajuste de los altavoces</b></summary>

El instalador prueba en este orden y se queda con lo primero que encuentra:

1. **asus.com**, solo en el M3607HA. Descarga el paquete de audio oficial (8 MB),
   comprueba que sea el original y copia solo el archivo de los altavoces. No ejecuta
   nada del paquete.
2. **Tu partición de Windows**, si tienes una. La monta en solo lectura, copia el
   archivo y la desmonta. GNOME puede pedirte la contraseña.
3. **Un ajuste neutro propio.** No corrige ni sube el volumen de los altavoces
   internos: sin conocer sus límites podrían distorsionar.

La app muestra «ajuste neutro» cuando usa el tercero. Para volver a buscar, ejecuta
`./install.sh` otra vez.

También puedes indicarlo tú:

```bash
./install.sh --windows /ruta/a/Windows    # por ejemplo, con BitLocker ya desbloqueado
./install.sh --xml archivo.xml            # un ajuste DAX3 que ya tengas
```

</details>

## Primeros pasos

1. **Pon música o un vídeo** y abre Vivobook Sound.
2. **Elige un perfil.** El cambio se oye al instante.
3. **Compara** con el interruptor de arriba, que alterna entre el sonido mejorado y el
   original. Iguala el volumen al comparar: lo más fuerte suele parecer mejor.
4. **Ajusta a tu gusto.** Todo se guarda solo.

Puedes cerrar la ventana: el sonido sigue mejorado.

### Perfiles

| Perfil | Para qué |
| --- | --- |
| **Dinámico** | Uso diario: voces claras y sonido amplio |
| **Película** | Envolvente, diálogos claros y volumen parejo |
| **Música** | Fiel a la mezcla original. Es el inicial |
| **Juego** | Envolvente para situar los sonidos |
| **Voz** | Llamadas, clases y pódcast |
| **Personalizado** | Tu propia combinación |

Cada perfil recuerda tus cambios. **Restablecer perfil** los deshace.

### Ecualizador y efectos

![Efectos y tipo de salida](docs/efectos.png)

| Control | Qué hace |
| --- | --- |
| **Ecualizador inteligente** | Equilibra el tono según lo que suena: Detallado, Equilibrado o Cálido |
| **Tu ecualización** | Diez bandas, de graves a agudos. **Poner a cero** las deja planas |
| **Sonido envolvente** | Amplía la escena y sitúa a tu alrededor los canales de películas y juegos 5.1 y 7.1. **Probar** lo demuestra |
| **Realce de diálogos** | Destaca las voces sobre la música y los efectos |
| **Volumen uniforme** | Reduce los saltos de volumen |
| **Compensar a volumen bajo** | Refuerza los graves que el oído pierde al bajar el volumen |

### Auriculares, Bluetooth, USB y HDMI

Conecta el dispositivo y elígelo en Fedora como siempre. La app reconoce qué es y
adapta el sonido:

| Salida | Cómo la trata |
| --- | --- |
| Auriculares con cable, Bluetooth o USB, también con adaptador de 2,4 GHz | Auriculares |
| Monitor o televisor por HDMI, altavoz Bluetooth o USB que se identifica como tal | Altavoces externos |
| Llamadas por Bluetooth; equipos de 5.1 o más por HDMI o USB | Sin cambios |

Algunos dispositivos no dicen qué son. Si se equivoca, corrígelo en **Escucha → Tipo de
salida**; lo recuerda para ese dispositivo.

### Desde la terminal

```bash
speaker-tuning status
speaker-tuning on
speaker-tuning off
speaker-tuning profile movie    # dynamic, movie, music, game, voice o custom
```

## Problemas frecuentes

**No noto diferencia.** Comprueba que el interruptor de arriba esté activado y que bajo
el nombre de la salida ponga «Sonido mejorado». El perfil Música es discreto a
propósito; prueba Dinámico o Película.

**Conecto los auriculares y sigue sonando por los altavoces.** Si alguna vez elegiste
una salida a mano, Fedora la conserva. Para que vuelva a cambiar sola:

```bash
wpctl clear-default
```

**Dice «ajuste neutro» y tengo un M3607HA.** Faltó internet o `7zip` al instalar.
Repite los pasos 1 y 3.

**Dice «El procesador de sonido está detenido».** Pulsa **Iniciar**. Si vuelve a pasar,
mira el motivo:

```bash
journalctl --user -u filter-chain -u wireplumber -b
```

**El sonido llega tarde en juegos.** El procesado añade 26 ms, que se suman a los del
Bluetooth. Elige **Sin cambios** en **Tipo de salida** para ese dispositivo. En los
altavoces internos esa opción no existe, y apagar el interruptor de arriba no quita el
retraso.

**Suena raro o saturado.** Restablece el perfil. Si usas EasyEffects u otro
ecualizador, apágalo para no procesar el sonido dos veces.

**La app está en otro idioma.** Sigue el del sistema. Está en español, inglés,
portugués, francés y alemán; con cualquier otro usa el inglés.

**Otra cosa.** Abre un
[issue](https://github.com/cschavezv03-ops/vivobook-speaker-tuning/issues) con tu
modelo, tu versión de Fedora y lo que muestran `speaker-tuning status` y el comando
`journalctl` de arriba. Antes de publicarlo, quita de ahí lo que no quieras compartir.

## Actualizar y desinstalar

Desde la carpeta del proyecto, para actualizar sin perder tus ajustes:

```bash
git pull && ./install.sh
```

Si la ventana estaba abierta, ciérrala y ábrela de nuevo.

Para quitarlo y volver al sonido original de Fedora:

```bash
./uninstall.sh
```

Tus ajustes quedan en `~/.config/vivobook-speaker-tuning` por si lo reinstalas; borra
esa carpeta si no los quieres.

## Qué no es

- **No es Dolby Atmos** ni contiene código o archivos de Dolby, y no está afiliado a
  Dolby ni a ASUS. El resultado se parece al de Windows, pero no es idéntico, y no se
  ha comparado con micrófono.
- **No decodifica Atmos.** De una pista Atmos se usa su base 5.1 o 7.1, sin los objetos
  ni la altura.
- **No envía datos.** La app no se conecta a internet; solo lo hace el instalador, para
  la descarga de asus.com.

## Para desarrolladores

| Parte | Función |
| --- | --- |
| `src/speaker_tuning.c` | Procesador LADSPA: 7.1 de entrada, estéreo de salida, cerca del 1 % de un núcleo |
| `vivobook_sound/tuning.py`, `neutral.py` | Lee el XML de Dolby; ajuste neutro propio |
| `vivobook_sound/engine.py` | Ajustes, configuración del filtro y cambios en vivo |
| `vivobook_sound/app.py`, `motion.py` | Interfaz GTK 4 / libadwaita y animaciones |
| `vivobook_sound/i18n.py`, `locale/*.po` | Idiomas; para añadir uno, basta otro archivo `.po` |
| `wireplumber/speaker-tuning.lua` | Reconoce la salida en uso y mueve el filtro hasta ella |
| `tools/fetch-tuning.sh`, `find-tuning.sh` | Obtiene el ajuste de asus.com o de Windows |

El filtro corre en `filter-chain.service`, aparte del servidor de audio: si falla, el
sonido sigue sin él. La interfaz toma del sistema el tema, el color de énfasis, el
contraste, el tamaño del texto, los iconos y las animaciones. La base acústica y las
fuentes están en [docs/audio.md](docs/audio.md).

```bash
make test                         # necesita python3-numpy
python3 tests/motion_check.py     # animaciones
python3 tests/ui_check.py         # idiomas, tamaños de texto y anchos
python3 tests/outputs_check.py    # tipos de salida; corta el sonido unos segundos
python3 tests/screenshot.py CARPETA
```

## Licencia

[MIT](LICENSE). Los XML de Dolby son propietarios: no se incluyen y `.gitignore` los
excluye. Cada equipo obtiene el suyo de ASUS o de su propio Windows.
