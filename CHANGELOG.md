# Changelog

Todos los cambios relevantes de GPU Switcher se documentan aquí.
El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y el versionado usa [SemVer](https://semver.org/lang/es/).

## [1.3.0] - 2026-12-24

### Añadido
- Iconos de estado: `gpu-switcher-intel` (verde), `gpu-switcher-radeon` (naranja) y `gpu-switcher-pending` (azul) generados también por `make_icons.py`.
- El icono de la bandeja cambia dinámicamente según el perfil activo, un cambio pendiente o una aplicación en curso.
- Notificaciones de escritorio al aplicar/actualizar, al producirse errores y al pedir confirmación de reinicio.
- Opción **Ver registro (log)** en el menú para abrir `/var/log/gpu-switcher.log`.
- Mensaje claro en lugar de traceback si faltan `python3-dbus` o `python3-gi`.

### Cambiado
- El estado de la Radeon distingue “suspendida (sin uso)” de “sin driver (apagada)” y de “no detectada”.

## [1.2.1] - 2026-12-24

### Corregido
- Completar en `install.sh` los cambios anunciados en 1.2.0: conservar el perfil existente al reinstalar y retirar la unidad systemd de usuario antigua.

## [1.2.0] - 2026-12-24

### Añadido
- Desinstalador `uninstall.sh` con opción `--purge`.
- Licencia MIT.
- Detección dinámica de la dGPU AMD por sysfs en la app y en `gpu-switcher-dgpu-off`.
- Comprobación de versión/componentes instalados y acción “Instalar/actualizar componentes del sistema” en el menú; se actualizan solos al aplicar un cambio.
- Rotación de logs y versión instalada incluidas en `install.sh`.
- Pruebas unitarias, `shellcheck` y workflow de CI.

### Corregido
- El autoarranque desactivado por el usuario se conserva al reinstalar; el instalador ya no sobrescribe esa preferencia.
- Se retira la unidad systemd de usuario antigua para dejar un único mecanismo de arranque (XDG autostart).
- El instalador copia todo el árbol del repo (sin `.git` ni cachés) y conserva el perfil existente en reinstalaciones.

## [1.1.0] - 2026-12-24

### Añadido
- Confirmación de dos clics antes de reiniciar (caduca a los 15 s).
- Estado de reinicio pendiente basado en `boot_id`, con perfil pendiente explícito.
- `flock` en el helper para impedir aplicaciones concurrentes.
- Rotación de `/var/log/gpu-switcher.log` mediante logrotate.
- Verificación del apagado de la dGPU leyendo su espacio de configuración PCI.

### Corregido
- `systemctl reboot` ahora informa del error si falla.
- La selección y la salida quedan bloqueadas mientras se aplica un cambio.
- `gpu-switcher-dgpu-off` devuelve código de error y escribe al journal cuando falla.
- El timeout de `pkexec` mata al grupo de procesos completo y avisa de que puede tardar.

## [1.0.0] - 2026-12-24

### Añadido
- Versión inicial: icono de bandeja StatusNotifierItem, perfiles Intel/Radeon,
  helper privilegiado, apagado de la Radeon vía `apple_gmux`, instalador y documentación.
