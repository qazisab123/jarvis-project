#!/usr/bin/env bash
# Copies Jarvis to ~/jarvis and starts it at every login.
# Turn autostart off:  rm ~/.config/autostart/jarvis.desktop
set -e
for file in jarvis_apps.py jarvis_hey.py; do
    [ -f "$HOME/Downloads/$file" ] || { echo "Nahi mili: ~/Downloads/$file"; exit 1; }
done
mkdir -p "$HOME/jarvis" "$HOME/.config/autostart"
cp "$HOME/Downloads/jarvis_apps.py" "$HOME/Downloads/jarvis_hey.py" "$HOME/jarvis/"

cat > "$HOME/jarvis/start.sh" <<'RUN'
#!/usr/bin/env bash
[ -f "$HOME/.openjarvis/secrets.env" ] && source "$HOME/.openjarvis/secrets.env"
export PATH="$HOME/.local/bin:$PATH"
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/jarvis.lock"
flock -n 9 || { echo "Jarvis pehle se chal raha hai."; sleep 5; exit 0; }
"$HOME/.openjarvis/.venv/bin/python" "$HOME/jarvis/jarvis_hey.py"
echo "Jarvis band ho gaya. Enter dabao."; read -r
RUN
chmod +x "$HOME/jarvis/start.sh"

cat > "$HOME/.config/autostart/jarvis.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Jarvis
Exec=gnome-terminal --title=Jarvis -- "$HOME/jarvis/start.sh"
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=15
DESK
echo "Ho gaya. Abhi chalane ke liye: ~/jarvis/start.sh"
