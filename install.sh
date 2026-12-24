#!/bin/bash
# Instalador de GPU Switcher.
# Uso: sudo ./install.sh [usuario]   o   pkexec ./install.sh
set -uo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

[ "$(id -u)" = "0" ] || { echo "ERROR: ejecuta este instalador como root (sudo o pkexec)" >&2; exit 1; }

TARGET_USER="${SUDO_USER:-}"
if [ -z "$TARGET_USER" ] && [ -n "${PKEXEC_UID:-}" ]; then
  TARGET_USER="$(id -nu "$PKEXEC_UID" 2>/dev/null || true)"
fi
if [ -z "$TARGET_USER" ] || [ "$TARGET_USER" = "root" ]; then
  TARGET_USER="${1:-}"
fi
if [ -z "$TARGET_USER" ] || [ "$TARGET_USER" = "root" ] || ! id "$TARGET_USER" >/dev/null 2>&1; then
  echo "ERROR: no se pudo determinar el usuario de escritorio. Usa: sudo $0 <usuario>" >&2
  exit 1
fi
USER_NAME="$TARGET_USER"
USER_HOME="$(getent passwd "$USER_NAME" | cut -d: -f6)"
USER_GROUP="$(id -gn "$USER_NAME")"
APP_DIR="$USER_HOME/.local/share/gpu-switcher"

# Si el repo se clonó en otra ruta, copiar todo el árbol de la app a
# ~/.local/share/gpu-switcher (sin .git ni cachés de Python).
if [ "$(realpath "$SRC_DIR")" != "$(realpath -m "$APP_DIR")" ]; then
  echo "Copiando la app a $APP_DIR..."
  install -d -m 0755 -o "$USER_NAME" -g "$USER_GROUP" "$APP_DIR" || { echo "ERROR: no se pudo crear $APP_DIR" >&2; exit 1; }
  if ! tar -C "$SRC_DIR" \
      --exclude='./.git' --exclude='__pycache__' --exclude='*.pyc' \
      --exclude='*.tmp' --exclude='*.log' -cf - . | tar -C "$APP_DIR" -xf -; then
    echo "ERROR: no se pudo copiar la app a $APP_DIR" >&2
    exit 1
  fi
  chown -R "$USER_NAME:$USER_GROUP" "$APP_DIR" || exit 1
fi

echo "Instalando componentes del sistema..."
install -d -m 0755 /usr/local/libexec /etc/gpu-switcher /etc/polkit-1/rules.d /etc/logrotate.d || { echo "ERROR: no se pudieron crear los directorios del sistema" >&2; exit 1; }
install -m 0755 "$SRC_DIR/gpu-switcher-helper" /usr/local/libexec/gpu-switcher-helper || { echo "ERROR: no se pudo instalar el helper" >&2; exit 1; }
install -m 0755 "$SRC_DIR/gpu-switcher-dgpu-off" /usr/local/libexec/gpu-switcher-dgpu-off || { echo "ERROR: no se pudo instalar el apagado de dGPU" >&2; exit 1; }
install -m 0644 "$SRC_DIR/gpu-switcher-dgpu-poweroff.service" /etc/systemd/system/gpu-switcher-dgpu-poweroff.service || { echo "ERROR: no se pudo instalar el servicio" >&2; exit 1; }
install -m 0644 "$SRC_DIR/gpu-switcher.logrotate" /etc/logrotate.d/gpu-switcher || { echo "ERROR: no se pudo instalar la rotación de logs" >&2; exit 1; }
install -m 0644 "$SRC_DIR/VERSION" /etc/gpu-switcher/version || { echo "ERROR: no se pudo instalar la versión" >&2; exit 1; }

cat > /etc/polkit-1/rules.d/49-gpu-switcher.rules <<RULES
// GPU Switcher: permitir al usuario $USER_NAME ejecutar solo el helper por pkexec sin pedir contraseña
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.policykit.exec" &&
        action.lookup("program") == "/usr/local/libexec/gpu-switcher-helper" &&
        subject.user == "$USER_NAME") {
        return polkit.Result.YES;
    }
});
RULES
chmod 0644 /etc/polkit-1/rules.d/49-gpu-switcher.rules

echo "Instalando lanzador y autoarranque para $USER_NAME..."
install -d -m 0755 -o "$USER_NAME" -g "$USER_GROUP" "$USER_HOME/.local/bin" "$USER_HOME/.config/autostart" || { echo "ERROR: no se pudieron crear los directorios del usuario" >&2; exit 1; }
cat > "$USER_HOME/.local/bin/gpu-switcher-tray" <<LAUNCHER
#!/bin/sh
exec /usr/bin/python3 "$APP_DIR/gpu_switcher_tray.py" "\$@"
LAUNCHER
chown "$USER_NAME:$USER_GROUP" "$USER_HOME/.local/bin/gpu-switcher-tray"
chmod 0755 "$USER_HOME/.local/bin/gpu-switcher-tray"

# Preservar la preferencia del usuario: solo se activa en una instalación
# nueva (sin archivo previo) o si ya estaba activo.
AUTOSTART_FILE="$USER_HOME/.config/autostart/gpu-switcher.desktop"
AUTOSTART_ENABLED_LINE="X-GNOME-Autostart-enabled=true"
if [ -f "$AUTOSTART_FILE" ] && grep -qE '^(Hidden=true|X-GNOME-Autostart-enabled=false)' "$AUTOSTART_FILE"; then
  echo "Respetando autoarranque desactivado por el usuario."
  AUTOSTART_ENABLED_LINE=$(printf 'X-GNOME-Autostart-enabled=false\nHidden=true')
fi

cat > "$AUTOSTART_FILE" <<DESKTOP
[Desktop Entry]
Type=Application
Name=GPU Switcher
Name[es]=Selector de GPU
Comment=Icono en la barra para elegir la GPU de arranque (Intel / Radeon)
Exec=$USER_HOME/.local/bin/gpu-switcher-tray
Icon=gpu-switcher
Terminal=false
$AUTOSTART_ENABLED_LINE
Categories=Utility;System;
DESKTOP
chown "$USER_NAME:$USER_GROUP" "$AUTOSTART_FILE"
chmod 0644 "$AUTOSTART_FILE"

# El autoarranque se gestiona solo con XDG autostart. Si existe la unidad
# systemd de usuario de versiones anteriores, se retira para no duplicar.
LEGACY_USER_UNIT="$USER_HOME/.config/systemd/user/gpu-switcher-tray.service"
LEGACY_USER_LINK="$USER_HOME/.config/systemd/user/default.target.wants/gpu-switcher-tray.service"
if [ -e "$LEGACY_USER_UNIT" ] || [ -L "$LEGACY_USER_LINK" ]; then
  echo "Eliminando unidad systemd de usuario antigua (se usa autoarranque XDG)..."
  rm -f "$LEGACY_USER_UNIT" "$LEGACY_USER_LINK"
fi

systemctl daemon-reload || { echo "ERROR: fallo systemctl daemon-reload" >&2; exit 1; }
systemctl enable gpu-switcher-dgpu-poweroff.service || { echo "ERROR: no se pudo habilitar el servicio de apagado" >&2; exit 1; }

CURRENT_PROFILE=""
[ -r /etc/gpu-switcher/profile ] && CURRENT_PROFILE="$(cat /etc/gpu-switcher/profile 2>/dev/null || true)"
case "$CURRENT_PROFILE" in
  intel|radeon)
    /usr/local/libexec/gpu-switcher-helper apply "$CURRENT_PROFILE" || { echo "ERROR: fallo al verificar el perfil existente" >&2; exit 1; }
    echo "OK instalado; usuario: $USER_NAME; perfil preservado: $CURRENT_PROFILE"
    ;;
  *)
    /usr/local/libexec/gpu-switcher-helper apply intel || { echo "ERROR: fallo al aplicar el perfil inicial" >&2; exit 1; }
    echo "OK instalado; usuario: $USER_NAME; perfil inicial: intel"
    ;;
esac
echo "Lanza la app con: $USER_HOME/.local/bin/gpu-switcher-tray &"
