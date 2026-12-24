#!/bin/sh
# StyleForge installer (Linux/macOS). Installs launchers to ~/.local/bin.
set -eu
SRC="$(cd "$(dirname "$0")" && pwd)"
BIN="${HOME}/.local/bin"
mkdir -p "$BIN"
cat > "$BIN/styleforge" <<WRAP
#!/bin/sh
exec env PYTHONPATH="$SRC\${PYTHONPATH:+:\$PYTHONPATH}" python3 -m styleforge "\$@"
WRAP
cat > "$BIN/styleforge-gui" <<WRAP
#!/bin/sh
exec env PYTHONPATH="$SRC\${PYTHONPATH:+:\$PYTHONPATH}" python3 -c "from styleforge.gui import main; raise SystemExit(main())" "\$@"
WRAP
chmod +x "$BIN/styleforge" "$BIN/styleforge-gui"
echo "Installed: $BIN/styleforge  $BIN/styleforge-gui"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: add $BIN to your PATH" ;; esac
echo "Next: styleforge setup   (GUI: styleforge gui, needs PyQt6)"
