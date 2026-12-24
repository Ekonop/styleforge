#!/bin/sh
# StyleForge installer (Linux/macOS). Installs launchers to ~/.local/bin.
set -eu
SRC="$(cd "$(dirname "$0")" && pwd)"
INSTALL_HOME="${STYLEFORGE_HOME:-$HOME}"
BIN="$INSTALL_HOME/.local/bin"
mkdir -p "$BIN"
SRC_QUOTED="$(python3 -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$SRC")"
cat > "$BIN/styleforge" <<WRAP
#!/bin/sh
src=$SRC_QUOTED
exec env PYTHONPATH="\$src\${PYTHONPATH:+:\$PYTHONPATH}" python3 -m styleforge "\$@"
WRAP
cat > "$BIN/styleforge-gui" <<WRAP
#!/bin/sh
src=$SRC_QUOTED
desktop="\$src/desktop/src-tauri/target/release/styleforge-desktop"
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
