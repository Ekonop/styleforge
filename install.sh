#!/bin/sh
# StyleForge installer (Linux/macOS). Installs launchers to ~/.local/bin.
set -eu
SRC="$(cd "$(dirname "$0")" && pwd)"
INSTALL_HOME="${STYLEFORGE_HOME:-$HOME}"
BIN="$INSTALL_HOME/.local/bin"
mkdir -p "$BIN"
SRC_QUOTED="$(python3 -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$SRC")"
APPIMAGE="$INSTALL_HOME/.local/opt/styleforge/StyleForge.AppImage"
APPIMAGE_QUOTED="$(python3 -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$APPIMAGE")"
if [ "$(uname -s)" = Linux ]; then
    VERSION="$(PYTHONPATH="$SRC" python3 -c 'from styleforge import VERSION; print(VERSION)')"
    for bundle in "$SRC"/desktop/src-tauri/target/release/bundle/appimage/StyleForge_"$VERSION"_*.AppImage; do
        [ -x "$bundle" ] || continue
        mkdir -p "$(dirname "$APPIMAGE")"
        if ! cmp -s "$bundle" "$APPIMAGE"; then
            pending="$(mktemp "$(dirname "$APPIMAGE")/.StyleForge.XXXXXX")"
            trap 'rm -f -- "$pending"' EXIT
            install -m 755 "$bundle" "$pending"
            mv -f "$pending" "$APPIMAGE"
            trap - EXIT
        fi
        echo "AppImage: $APPIMAGE"
        break
    done
fi
cat > "$BIN/styleforge" <<WRAP
#!/bin/sh
src=$SRC_QUOTED
exec env PYTHONPATH="\$src\${PYTHONPATH:+:\$PYTHONPATH}" python3 -m styleforge "\$@"
WRAP
cat > "$BIN/styleforge-gui" <<WRAP
#!/bin/sh
src=$SRC_QUOTED
desktop=$APPIMAGE_QUOTED
if [ -x "\$desktop" ]; then
    exec "\$desktop" "\$@"
fi
exec env PYTHONPATH="\$src\${PYTHONPATH:+:\$PYTHONPATH}" python3 -c "from styleforge.gui import main; raise SystemExit(main())" "\$@"
WRAP
chmod +x "$BIN/styleforge" "$BIN/styleforge-gui"
if [ "$(uname -s)" = Linux ]; then
    python3 "$SRC/styleforge/linux_install.py" "$SRC" "$INSTALL_HOME"
fi
echo "Installed: $BIN/styleforge  $BIN/styleforge-gui"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: add $BIN to your PATH" ;; esac
echo "Next: styleforge setup   (desktop: styleforge-gui)"
