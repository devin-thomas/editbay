"""The editbay configuration, read the same way by every tool that needs it.

Each file adds its keys over the one before: ~/.config/editbay/config.json (or the file EDITBAY_CONFIG names), the project's
editbay.json, then the file given with --config. A project file with one key keeps everything else the user has set, and one
that names a voice under "tts" keeps the user's other voices.
Import: data, path = editbay_config.load(path=None, *folders)
folders: where editbay.json may be, first match wins; each is looked in and then its parent, so hf/ and beats/ find it too.
path: the last file read, or None. Handing it on as --config gives the next tool the same settings.
"""
import json, os


def load(path=None, *folders):
    files = [os.environ.get("EDITBAY_CONFIG") or "~/.config/editbay/config.json"]
    near = [os.path.join(place, "editbay.json") for f in folders if f for place in (f, os.path.dirname(os.path.abspath(f)))]
    files += [p for p in near if os.path.isfile(p)][:1]
    if path:
        if not os.path.isfile(os.path.expanduser(path)):
            raise SystemExit(f"editbay: no config at {path}")
        files.append(path)
    merged, last = {}, None
    for name in files:
        name = os.path.abspath(os.path.expanduser(name))
        if os.path.isfile(name):
            try:
                with open(name, encoding="utf-8") as f:
                    data = json.load(f)
            except ValueError as e:
                raise SystemExit(f"editbay: {name} is not valid JSON: {e}")
            if isinstance(data.get("tts"), dict) and isinstance(merged.get("tts"), dict):
                voices = {**merged["tts"].get("voices", {}), **data["tts"].get("voices", {})}
                data = {**data, "tts": {**merged["tts"], **data["tts"], "voices": voices}}
            merged.update(data)
            last = name
    return merged, last
