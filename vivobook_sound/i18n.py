"""Texts in the language of the desktop.

English is the language of the source. The others are standard .po files, read
directly so that installing needs no extra tools.
"""
import ast
import locale
import pathlib

from gi.repository import GLib

FOLDER = pathlib.Path(__file__).parent / "locale"


def read(path):
    """The messages of a .po file."""
    messages, key, field = {}, "", None
    for line in path.read_text(encoding="utf-8").splitlines():
        word, _, rest = line.partition(" ")
        if word in ("msgid", "msgstr"):
            field, line = word, rest
            if word == "msgid":
                key = ""
            else:
                messages[key] = ""
        elif not line.startswith('"'):
            continue
        if field == "msgid":
            key += ast.literal_eval(line)
        else:
            messages[key] += ast.literal_eval(line)
    messages.pop("", None)      # the header
    return messages


def choose(names):
    """The first of the user's languages that is available; else English."""
    for name in names:
        language = name.partition(".")[0].partition("@")[0].partition("_")[0]
        if language == "en":
            break
        if (FOLDER / f"{language}.po").exists():
            return language
    return "en"


def decimal(text):
    """Write a number with the decimal mark of the user's region."""
    return text.replace(".", locale.localeconv()["decimal_point"] or ".")


try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:      # the configured locale is not installed
    pass
language = choose(GLib.get_language_names())
_messages = {} if language == "en" else read(FOLDER / f"{language}.po")


def _(text):
    return _messages.get(text) or text
