"""speaker-tuning: control the sound from a terminal."""
import argparse
import sys

from . import engine, tuning


def load():
    return engine.Settings(tuning.load(engine.TUNING_FILE))


def apply(settings):
    settings.save()
    engine.write_filter(settings)
    engine.Live().push(settings.controls())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="speaker-tuning", description=__doc__)
    sub = ap.add_subparsers(dest="command")
    for name, text in (("on", "turn the processing on"),
                       ("off", "hear the original sound"),
                       ("status", "show what is active")):
        sub.add_parser(name, help=text)
    sub.add_parser("profile", help="choose a profile").add_argument(
        "name", choices=list(tuning.PROFILES))
    setup = sub.add_parser("setup")  # used by install.sh
    setup.add_argument("--sink", default="")
    args = ap.parse_args(argv)

    try:
        settings = load()
        if args.command == "setup":
            settings.general["sink"] = args.sink
            settings.save()
            engine.write_filter(settings)
            engine.Live().send_outputs(settings.general["outputs"])
            return 0
        if args.command in ("on", "off"):
            settings.general["enabled"] = args.command == "on"
            apply(settings)
        elif args.command == "profile":
            settings.general["profile"] = args.name
            apply(settings)
        _, values, output = engine.Live().find()
    except engine.EngineError as err:
        print(f"speaker-tuning: {err}", file=sys.stderr)
        return 1
    print(f"{'on' if values.get('Enabled', 0) > 0.5 else 'off'}, "
          f"profile {settings.profile}, "
          f"output {(output or {}).get('kind', 'unknown')}, "
          f"{'neutral' if settings.tuned['neutral'] else 'manufacturer'} tuning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
