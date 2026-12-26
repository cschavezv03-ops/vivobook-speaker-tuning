# Vivobook Speaker Tuning

Lleva a Fedora el ajuste de altavoces que Dolby Atmos aplica en Windows. Está
hecho para el ASUS Vivobook S 16 M3607HA (Realtek ALC256, subsistema
`1043:3241`) con Fedora 45, PipeWire 1.6 y WirePlumber 0.5.

En Windows, los altavoces internos suenan mejor porque el controlador Dolby DAX3
corrige su respuesta con un ajuste medido para cada modelo. En Linux el audio
llega a los altavoces sin ningún procesado. Este proyecto lee ese ajuste de tu
propia instalación de Windows y lo aplica con un plugin LADSPA dentro de PipeWire.

## Qué se aplica

| Etapa del perfil `music` | Origen de los valores | Fidelidad |
| --- | --- | --- |
| Ecualización del altavoz, 20 bandas | XML de Dolby | Mismas ganancias por banda |
| Refuerzo de volumen (+6 dB) y limitador | XML de Dolby; limitador propio | Aproximada |
| Compresor de 3 grupos | XML de Dolby; tiempos propios | Aproximada |
| Regulador de 20 bandas, protege el altavoz | XML de Dolby; tiempos propios | Aproximada |
| Ecualización inteligente | Curva y cantidad del XML; algoritmo propio | Aproximada |

No es Dolby Atmos ni contiene código de Dolby. Los algoritmos de Dolby son
cerrados, así que el resultado se acerca al de Windows, pero no es idéntico. No
se ha comparado con un micrófono. Tampoco se decodifican pistas Atmos ni se
virtualiza el sonido envolvente; el perfil `music` de Windows tampoco lo hace.

El filtro actúa solo con los altavoces internos. Con auriculares, HDMI o
Bluetooth el audio pasa sin cambios.

## Instalación

Requiere `gcc`, `make`, `python3`, `pactl` y una partición de Windows con el
controlador de audio de ASUS. No necesita `sudo`.

```bash
./install.sh
```

La primera vez monta la partición de Windows en solo lectura, copia el ajuste a
`~/.local/share/vivobook-speaker-tuning/` y la desmonta. GNOME puede pedir la
contraseña. Si la partición usa BitLocker, desbloquéala antes e indica la ruta:

```bash
./install.sh --windows /ruta/a/windows
```

También acepta `--xml ARCHIVO` y `--profile NOMBRE`. De los otros perfiles
(`dynamic`, `movie`, `game`, `voice`) se aplican las etapas de la tabla; no se
implementan el nivelador de volumen, el realce de diálogos ni el virtualizador.

## Uso

Se inicia con la sesión. Para comparar con el sonido original:

```bash
speaker-tuning off
speaker-tuning on
```

Con el ajuste activo todo suena más fuerte, y lo más fuerte suele parecer mejor.
Para comparar con justicia, iguala el volumen.

Para quitarlo todo: `./uninstall.sh`.

## Cómo funciona

- `src/speaker_tuning.c`: el procesador. Trabaja por STFT (1024 muestras) y
  añade 26 ms de latencia.
- `tools/find-tuning.sh`: localiza el XML del códec en Windows.
- `tools/dax2conf.py`: convierte el XML en un filtro de PipeWire. `--dump`
  muestra el ajuste.
- `wireplumber/speaker-tuning.lua`: desactiva el filtro cuando la salida activa
  no son los altavoces.

El filtro corre en `filter-chain.service`, separado del servidor de audio: si
falla, el sonido sigue funcionando sin él.

## Pruebas y diagnóstico

```bash
make test
systemctl --user status filter-chain
journalctl --user -u filter-chain -u wireplumber -b
```

Las pruebas necesitan `python3-numpy`.

## Licencia

MIT. Los XML de Dolby son propietarios: no se incluyen y `.gitignore` los excluye.
La lectura del formato se apoya en lo documentado por
[thinkpad-dolby-pipewire](https://github.com/Lucacux/thinkpad-dolby-pipewire).
