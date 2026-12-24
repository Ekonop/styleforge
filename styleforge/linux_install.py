"""Install and verify the Linux user application launcher."""
import configparser
import os
import shutil
import sys
from pathlib import Path


def locations(home, env):
    data = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share")
    return (home / ".local" / "bin" / "styleforge-gui",
            data / "applications" / "styleforge.desktop",
            data / "icons" / "hicolor" / "128x128" / "apps" / "styleforge.png")


def desktop_exec(launcher):
    value = str(launcher).replace("%", "%%")
    for char in ('\\', '"', '`', '$'):
        value = value.replace(char, '\\' + char)
    return '"' + value.replace('\\', '\\\\') + '"'


def install(source, home, env):
    launcher, entry, icon = locations(home, env)
    entry.parent.mkdir(parents=True, exist_ok=True)
    icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / "desktop" / "src-tauri" / "icons" / "icon.png", icon)
    entry.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=StyleForge\n"
        "Comment=Manage agent profiles and check projects\n"
        f"Exec={desktop_exec(launcher)}\n"
        "Icon=styleforge\n"
        "Terminal=false\n"
        "Categories=Development;\n", encoding="utf-8",
    )
    return entry


def doctor(home, env):
    launcher, entry, icon = locations(home, env)
    if not any(path.exists() for path in (launcher, entry, icon)):
        return [{"check": "desktop-entry", "ok": True, "detail": "User launcher is not installed"}]
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read(entry, encoding="utf-8")
        desktop = config["Desktop Entry"]
    except (OSError, configparser.Error, KeyError):
        desktop = {}
    exec_ok = desktop.get("Exec") in (desktop_exec(launcher), str(launcher))
    return [
        {"check": "desktop-entry", "ok": desktop.get("Type") == "Application",
         "detail": str(entry)},
        {"check": "desktop-exec", "ok": exec_ok and launcher.is_file() and os.access(launcher, os.X_OK),
         "detail": str(launcher)},
        {"check": "desktop-icon", "ok": desktop.get("Icon") == "styleforge" and icon.is_file(),
         "detail": str(icon)},
    ]


if __name__ == "__main__":
    print(f"Application menu: {install(Path(sys.argv[1]), Path(sys.argv[2]), os.environ)}")
