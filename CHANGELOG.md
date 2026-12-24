# Changelog

Todos los cambios relevantes de GPU Switcher se documentan aquí.
El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y el versionado usa [SemVer](https://semver.org/lang/es/).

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
