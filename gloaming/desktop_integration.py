"""Register the checkout's launcher when Plasma has no installed desktop entry."""

import os
from pathlib import Path


def register_dev_launcher(launcher: Path, home: Path) -> None:
    root = launcher.parent
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    data_dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    dest = data_home / "applications/gloaming.desktop"
    if dest.exists() or any((Path(directory) / "applications/gloaming.desktop").is_file()
                            for directory in data_dirs if directory):
        return

    # Exec quoting is parsed after desktop-entry string escapes. Double the
    # percent to keep literal field codes in a checkout directory name.
    command = str(launcher).replace("%", "%%")
    command = "".join("\\" + char if char in '\\"$`' else char for char in command)
    command = command.replace("\\", "\\\\")
    replacements = {
        "Exec": f'/bin/sh "{command}"',
        "Icon": str(root / "assets/gloaming.svg").replace("\\", "\\\\"),
    }
    template = (root / "gloaming.desktop").read_text(encoding="utf-8")
    content = "\n".join(
        f"{key}={replacements[key]}" if (key := line.partition("=")[0]) in replacements else line
        for line in template.splitlines()
    ) + "\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with dest.open("x", encoding="utf-8") as entry:
            entry.write(content)
    except FileExistsError:
        pass
