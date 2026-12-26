[Español](README.md) · **English**

# Vivobook Sound

Better sound for your laptop on Fedora: profiles, equalizer and surround sound for the
speakers, headphones and whatever you connect over Bluetooth, USB or HDMI.
Windows is not needed.

![Vivobook Sound main window](docs/window.png)

[Install](#installation) · [Use](#first-steps) · [Fix problems](#troubleshooting) ·
[Uninstall](#updating-and-uninstalling)

## Will it work on my laptop?

It is meant for any laptop running Fedora and GNOME. What changes from model to model is
how much the internal speakers improve:

| Your laptop | Internal speakers | Headphones, Bluetooth, USB and HDMI |
| --- | --- | --- |
| ASUS Vivobook S 16 **M3607HA** | Corrected with the tuning ASUS publishes for that model | All the processing |
| Another one with a Realtek audio chip, Dolby Atmos and Windows installed | Corrected with the tuning in its Windows | All the processing |
| Any other | Profiles, equalizer and effects, without a correction for the model | All the processing |

It has only been tested on an M3607HA with Fedora 45. It needs libadwaita 1.7, so it does
not work on versions older than Fedora 42. If you use it on another laptop, tell us in
[Issues](https://github.com/cschavezv03-ops/vivobook-speaker-tuning/issues).

To find out your model:

```bash
cat /sys/class/dmi/id/board_name
```

## Installation

**1. Install what it needs.** This is the only step that asks for your administrator
password.

```bash
sudo dnf install git gcc make pulseaudio-utils python3-gobject libadwaita 7zip
```

**2. Download the project.**

```bash
git clone https://github.com/cschavezv03-ops/vivobook-speaker-tuning.git
cd vivobook-speaker-tuning
```

**3. Install it**, without `sudo`. The sound stops for a moment.

```bash
./install.sh
```

It says `Installed` when done. Open **Vivobook Sound** from the applications menu.
There is no need to restart, and from then on it starts by itself when you log in.

<details>
<summary><b>Where the speaker tuning comes from</b></summary>

The installer tries these in order and keeps the first one it finds:

1. **asus.com**, only on the M3607HA. It downloads the official audio package (8 MB),
   checks that it is the original and copies only the speaker file. Nothing in the
   package is run.
2. **Your Windows partition**, if you have one. It is mounted read-only, the file is
   copied and the partition is unmounted. GNOME may ask for your password.
3. **A neutral tuning of our own.** It neither corrects the internal speakers nor makes
   them louder: without knowing their limits, they could distort.

The app shows “neutral tuning” when it uses the third. To search again, run
`./install.sh` once more.

You can also point to it yourself:

```bash
./install.sh --windows /path/to/Windows    # for example, with BitLocker already unlocked
./install.sh --xml file.xml                # a DAX3 tuning you already have
```

</details>

## First steps

1. **Play some music or a video** and open Vivobook Sound.
2. **Choose a profile.** You hear the change at once.
3. **Compare** with the switch at the top, which alternates between the enhanced and the
   original sound. Match the volume when comparing: louder usually seems better.
4. **Adjust it to your taste.** Everything is saved by itself.

You can close the window: the sound stays enhanced.

### Profiles

| Profile | What it is for |
| --- | --- |
| **Dynamic** | Everyday use: clear voices and a wide sound |
| **Movie** | Surround, clear dialogue and an even volume |
| **Music** | True to the original mix. The initial one |
| **Game** | Surround to locate sounds |
| **Voice** | Calls, lessons and podcasts |
| **Custom** | Your own combination |

Each profile remembers your changes. **Reset profile** undoes them.

### Equalizer and effects

![Effects and output type](docs/effects.png)

| Control | What it does |
| --- | --- |
| **Smart equalizer** | Balances the tone according to what is playing: Detailed, Balanced or Warm |
| **Your equalization** | Ten bands, from bass to treble. **Set to zero** flattens them |
| **Surround sound** | Widens the scene and places the channels of 5.1 and 7.1 movies and games around you. **Test** demonstrates it |
| **Dialogue boost** | Brings voices out over music and effects |
| **Even volume** | Reduces volume jumps |
| **Compensate at low volume** | Restores the bass the ear loses when the volume is low |

### Headphones, Bluetooth, USB and HDMI

Connect the device and choose it in Fedora as usual. The app recognizes what it is and
adapts the sound:

| Output | How it is treated |
| --- | --- |
| Wired, Bluetooth or USB headphones, including 2.4 GHz dongles | Headphones |
| HDMI monitor or TV; Bluetooth or USB speaker that identifies itself as one | External speakers |
| Bluetooth calls; 5.1 or larger systems over HDMI or USB | Unchanged |

Some devices do not say what they are. If the app gets one wrong, correct it in
**Listening → Output type**; it is remembered for that device.

### From the terminal

```bash
speaker-tuning status
speaker-tuning on
speaker-tuning off
speaker-tuning profile movie    # dynamic, movie, music, game, voice or custom
```

## Troubleshooting

**I cannot hear a difference.** Check that the switch at the top is on and that it says
“Enhanced sound” under the name of the output. The Music profile is subtle on purpose;
try Dynamic or Movie.

**I connect my headphones and the speakers keep playing.** If you ever chose an output by
hand, Fedora keeps it. To let it switch by itself again:

```bash
wpctl clear-default
```

**It says “neutral tuning” and I have an M3607HA.** The internet connection or `7zip` was
missing during the installation. Repeat steps 1 and 3.

**It says “The sound processor is stopped”.** Press **Start**. If it happens again, look
at the reason:

```bash
journalctl --user -u filter-chain -u wireplumber -b
```

**Sound arrives late in games.** The processing adds 26 ms, on top of Bluetooth's own
delay. Choose **Unchanged** in **Output type** for that device. The internal speakers do
not have that option, and turning off the switch at the top does not remove the delay.

**It sounds odd or distorted.** Reset the profile. If you use EasyEffects or another
equalizer, turn it off so the sound is not processed twice.

**The app is in another language.** It follows the system's. It is available in English,
Spanish, Portuguese, French and German; with any other it uses English.

**Something else.** Open an
[issue](https://github.com/cschavezv03-ops/vivobook-speaker-tuning/issues) with your
model, your Fedora version and what `speaker-tuning status` and the `journalctl` command
above show. Before posting it, remove anything you do not want to share.

## Updating and uninstalling

From the project folder, to update without losing your settings:

```bash
git pull && ./install.sh
```

If the window was open, close it and open it again.

To remove it and go back to Fedora's original sound:

```bash
./uninstall.sh
```

Your settings stay in `~/.config/vivobook-speaker-tuning` in case you install it again;
delete that folder if you do not want them.

## What it is not

- **It is not Dolby Atmos**, contains no Dolby code or files, and is not affiliated with
  Dolby or ASUS. The result resembles the one on Windows but is not identical, and it has
  not been compared with a microphone.
- **It does not decode Atmos.** Of an Atmos track it uses the 5.1 or 7.1 base, without
  the objects or the height.
- **It sends no data.** The app does not connect to the internet; only the installer
  does, for the download from asus.com.

## For developers

| Part | Purpose |
| --- | --- |
| `src/speaker_tuning.c` | LADSPA processor: 7.1 in, stereo out, about 1 % of one core |
| `vivobook_sound/tuning.py`, `neutral.py` | Reads Dolby's XML; our own neutral tuning |
| `vivobook_sound/engine.py` | Settings, filter configuration and live changes |
| `vivobook_sound/app.py`, `motion.py` | GTK 4 / libadwaita interface and animations |
| `vivobook_sound/i18n.py`, `locale/*.po` | Languages; to add one, another `.po` file is enough |
| `wireplumber/speaker-tuning.lua` | Recognizes the output in use and moves the filter to it |
| `tools/fetch-tuning.sh`, `find-tuning.sh` | Gets the tuning from asus.com or from Windows |

The filter runs in `filter-chain.service`, apart from the audio server: if it fails, the
sound goes on without it. The interface takes the theme, accent colour, contrast, text
size, icons and animations from the system. The acoustic basis and the sources are in
[docs/audio.md](docs/audio.md), in Spanish.

```bash
make test                         # needs python3-numpy
python3 tests/motion_check.py     # animations
python3 tests/ui_check.py         # languages, text sizes and widths
python3 tests/outputs_check.py    # output types; interrupts the sound for a few seconds
python3 tests/screenshot.py FOLDER
```

## License

[MIT](LICENSE). Dolby's XML files are proprietary: they are not included and `.gitignore`
excludes them. Each laptop gets its own from ASUS or from its own Windows.
