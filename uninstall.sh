#!/bin/bash
# Desinstalador de GPU Switcher.
# Uso: sudo ./uninstall.sh [--purge] [usuario]
#   --purge   elimina también la copia de la app en ~/.local/share/gpu-switcher
set -uo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

usage() {
  echo "Uso: sudo $0 [--purge] [usuario]"
}

[ "$(id -u)" = "0" ] || { echo "ERROR: ejecuta este desinstalador como root (sudo o pkexec)" >&2; exit 1; }

PURGE=0
USER_ARG=""
for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "ERROR: opción desconocida: $arg" >&2; usage >&2; exit 2 ;;
    *)
      if [ -n "$USER_ARG" ]; then
        echo "ERROR: sobra el argumento: $arg" >&2; usage >&2; exit 2
      fi
      USER_ARG="$arg"
      ;;
  esac
done

TARGET_USER="${SUDO_USER:-}"
if [ -z "$TARGET_USER" ] && [ -n "${PKEXEC_UID:-}" ]; then
  TARGET_USER="$(id -nu "$PKEXEC_UID" 2>/dev/null || true)"
fi
if [ -z "$TARGET_USER" ] || [ "$TARGET_USER" = "root" ]; then
  TARGET_USER="$USER_ARG"
fi
if [ -z "$TARGET_USER" ] || [ "$TARGET_USER" = "root" ] || ! id "$TARGET_USER" >/dev/null 2>&1; then
  echo "ERROR: no se pudo determinar el usuario de escritorio. Usa: sudo $0 [--purge] <usuario>" >&2
  exit 1
fi
USER_NAME="$TARGET_USER"
USER_HOME="$(getent passwd "$USER_NAME" | cut -d: -f6)"
USER_GROUP="$(id -gn "$USER_NAME")"
APP_DIR="$USER_HOME/.local/share/gpu-switcher"

# No desinstalar mientras hay una operación del helper en curso.
if command -v flock >/dev/null 2>&1; then
  exec 9>/run/lock/gpu-switcher.lock || true
  flock -n 9 || { echo "ERROR: hay una operación de GPU Switcher en curso; intenta de nuevo en unos minutos" >&2; exit 1; }
fi

echo "Deteniendo la app de bandeja..."
pkill -u "$USER_NAME" -f "$APP_DIR/gpu_switcher_tray.py" 2>/dev/null || true

echo "Eliminando componentes del sistema..."
systemctl disable --now gpu-switcher-dgpu-poweroff.service >/dev/null 2>&1 || true

NEED_INITRAMFS=0
if [ -e /etc/modprobe.d/zz-gpu-switcher.conf ]; then
  NEED_INITRAMFS=1
fi
rm -f /etc/systemd/system/gpu-switcher-dgpu-poweroff.service \
      /usr/local/libexec/gpu-switcher-helper \
      /usr/local/libexec/gpu-switcher-dgpu-off \
      /etc/polkit-1/rules.d/49-gpu-switcher.rules \
      /etc/logrotate.d/gpu-switcher \
      /etc/modprobe.d/zz-gpu-switcher.conf
rm -rf /etc/gpu-switcher
rm -f /var/log/gpu-switcher.log /var/log/gpu-switcher.log.*
systemctl daemon-reload >/dev/null 2>&1 || true

echo "Eliminando lanzador, autoarranque, iconos y estado de $USER_NAME..."
rm -f "$USER_HOME/.config/autostart/gpu-switcher.desktop" \
      "$USER_HOME/.local/bin/gpu-switcher-tray" \
      "$USER_HOME/.config/systemd/user/gpu-switcher-tray.service" \
      "$USER_HOME/.config/systemd/user/default.target.wants/gpu-switcher-tray.service"
if [ -d "$USER_HOME/.local/share/icons" ]; then
  find "$USER_HOME/.local/share/icons" -type f -path '*/apps/*' \
    \( -name 'gpu-switcher*.png' -o -name 'gpu-switcher*.svg' \) -delete 2>/dev/null || true
fi
rm -rf "$USER_HOME/.config/gpu-switcher"

RC=0
if [ "$NEED_INITRAMFS" = "1" ]; then
  if command -v update-initramfs >/dev/null 2>&1; then
    echo "Reconstruyendo initramfs para volver a habilitar la Radeon..."
    if ! update-initramfs -u -k all; then
      echo "ERROR: falló update-initramfs; ejecuta 'sudo update-initramfs -u -k all' antes de reiniciar" >&2
      RC=1
    fi
  else
    echo "AVISO: update-initramfs no está instalado; el bloqueo de la Radeon puede seguir activo hasta reconstruir el initramfs" >&2
    RC=1
  fi
fi

if [ "$PURGE" = "1" ]; then
  echo "Eliminando la copia de la app en $APP_DIR..."
  rm -rf "$APP_DIR"
else
  echo "Código conservado en $APP_DIR (usa --purge para eliminarlo)."
fi

echo "GPU Switcher desinstalado. Reinicia para volver a arrancar con la Radeon."
exit "$RC"
