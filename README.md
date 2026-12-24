<p align="center">
  <img src="icons/Cutefish/apps/scalable/gpu-switcher.svg" width="96" alt="GPU Switcher">
</p>

# GPU Switcher

Selector de GPU de arranque para **MacBook Pro 14,3 (Touch Bar / T1)** con Linux. Añade un icono en la bandeja del sistema para elegir entre:

- **Intel — Radeon apagada (recomendado):** arranca solo con la GPU Intel (`i915`), bloquea `amdgpu`/`radeon` y corta la alimentación de la Radeon a través del **gmux de Apple**. Pensado para ahorrar batería y reducir temperatura.
- **Radeon — habilitada:** arranca con ambos drivers (`i915` para la pantalla y `amdgpu` para la Radeon).

El perfil se guarda en disco y el cambio se aplica en el siguiente reinicio.

Probado en:

- MacBookPro14,3 (T1), Radeon Pro 555, `apple_gmux` 4.0.29.
- Debian 13 (trixie), kernel `6.12.122+deb13-amd64`.
- Cutefish / Wayland (StatusNotifierItem).

## Características

- Icono en la bandeja con el estado actual de la Radeon y del perfil configurado; el icono cambia de color según el estado (verde Intel, naranja Radeon, azul cambio pendiente/aplicando).
- Notificaciones de escritorio al aplicar un cambio, al fallar una operación y al pedir confirmación de reinicio.
- Cambio entre perfiles y aviso de “reiniciar para aplicar”.
- Helper privilegiado ejecutado mediante `pkexec`; la app de usuario nunca se ejecuta como root.
- Perfil Intel:
  - Escribe `/etc/modprobe.d/zz-gpu-switcher.conf` bloqueando `amdgpu` y `radeon`.
  - Reconstruye el initramfs con `update-initramfs -u -k all`.
  - Activa `gpu-switcher-dgpu-poweroff.service`, que apaga la dGPU al arrancar mediante el puerto `0x50` de `apple_gmux`.
- Perfil Radeon: elimina el bloqueo de módulos y reconstruye el initramfs.
- Opción “Iniciar con el sistema” mediante autoarranque XDG (único mecanismo; el instalador respeta si lo desactivaste).
- Detección automática de la dGPU AMD por sysfs, sin dirección PCI fija.
- Confirmación en dos clics antes de reiniciar y estado pendiente ligado al arranque (`boot_id`).
- Aviso y actualización de los componentes del sistema cuando el repo cambia; versión visible en el menú.
- Instalador desatendido para los componentes del sistema y del usuario, y desinstalador con `--purge`.

## Requisitos

- Un MacBook Pro con gmux de Apple y GPU dedicada Radeon; el proyecto está ajustado a `MacBookPro14,3` y a la dirección PCI `0000:01:00.0`.
- `systemd`, `initramfs-tools`, `kmod`, `pkexec`/polkit.
- Python 3 con `python3-dbus` y `python3-gi` (GObject).
- Un escritorio con soporte StatusNotifierItem (probado con Cutefish).

En Debian 13:

```bash
sudo apt install python3-dbus python3-gi gir1.2-glib-2.0 pkexec polkitd initramfs-tools kmod git
```

## Instalación

```bash
git clone https://github.com/soycanopa/gpu-switcher.git ~/.local/share/gpu-switcher
cd ~/.local/share/gpu-switcher
pkexec ./install.sh
~/.local/bin/gpu-switcher-tray &
```

El instalador:

1. Instala `/usr/local/libexec/gpu-switcher-helper`, `/usr/local/libexec/gpu-switcher-dgpu-off`, la unidad systemd, la regla polkit, la rotación de logs (`/etc/logrotate.d/gpu-switcher`) y la versión instalada (`/etc/gpu-switcher/version`).
2. Crea el lanzador `~/.local/bin/gpu-switcher-tray` y el autoarranque XDG `~/.config/autostart/gpu-switcher.desktop`. Si el autoarranque ya estaba desactivado, lo deja desactivado. Si existe la unidad systemd de usuario antigua `gpu-switcher-tray.service`, la retira.
3. En una instalación nueva activa el perfil inicial **Intel**; en una reinstalación conserva el perfil que ya estuviera configurado (y verifica que el initramfs coincida).

Si el repositorio se clona en otra ruta, `install.sh` copia todo el árbol de la app (sin `.git` ni cachés) a `~/.local/share/gpu-switcher` antes de instalar. También se puede ejecutar con `sudo ./install.sh [usuario]` si se necesita indicar el usuario de escritorio explícitamente.

Tras actualizar el repo con `git pull`, la app detecta que los componentes del sistema no coinciden y muestra **Instalar/actualizar componentes del sistema** en el menú; también se actualizan automáticamente al pulsar **Aplicar cambio**.

## Uso

Al iniciar sesión aparece el icono de GPU Switcher en la bandeja. El menú permite:

- Seleccionar **Intel** o **Radeon** (bloqueado mientras se aplica un cambio).
- Ver el estado actual de la Radeon, el arranque configurado y, si hay cambio pendiente, el perfil que se aplicará al reiniciar.
- Pulsar **Aplicar cambio (requiere reiniciar)**. Puede tardar varios minutos porque reconstruye el initramfs; si falla o caduca el tiempo, se muestra el error en el menú.
- **Reiniciar ahora** cuando haya un cambio pendiente. Requiere un segundo clic de confirmación (caduca a los 15 s); si `systemctl reboot` falla, se muestra el error.
- **Instalar/actualizar componentes del sistema** si el repo y lo instalado no coinciden (pide contraseña una vez).
- **Ver registro (log)** para abrir `/var/log/gpu-switcher.log` con la aplicación predeterminada; si el archivo no existe o no se puede leer, se avisa mediante notificación y en el menú.
- Ver la versión de la app y la instalada en el sistema.
- Activar o desactivar **Iniciar con el sistema**; la preferencia se conserva al reinstalar.
- Salir de la app (también bloqueado mientras se aplica un cambio).

Si faltan las dependencias de Python (`python3-dbus` o `python3-gi`), la app muestra un mensaje claro con el comando `apt install` necesario en lugar de un traceback.

El estado seleccionado y el cambio pendiente se guardan en `~/.config/gpu-switcher/state.json`; el perfil configurado del sistema está en `/etc/gpu-switcher/profile`.

## Cómo funciona el apagado de la Radeon

El kernel apaga la GPU dedicada desde `gmux_set_discrete_state()` cuando un driver (por ejemplo `amdgpu`) participa en `vga_switcheroo`. Con el perfil Intel, `amdgpu` está bloqueado, así que ningún driver pide ese apagado.

Para resolverlo, `gpu-switcher-dgpu-off` escribe directamente la misma secuencia en el puerto `0x50` (`GMUX_PORT_DISCRETE_POWER`) mediante el debugfs de `apple_gmux`:

1. Selecciona el puerto `0x50` (80 en decimal).
2. Escribe `1` (bajada de alimentación).
3. Escribe `0` (estado apagado).

La unidad systemd se ejecuta al principio del arranque, después de udev, `modules-load` y `sys-kernel-debug.mount`, y antes de `basic.target`. Lleva `DefaultDependencies=no` para evitar un ciclo de ordenación con las dependencias implícitas de systemd.

Cuando la Radeon queda apagada, el espacio de configuración PCI devuelve `0xff` y `lspci` puede mostrarla con un tipo de cabecera desconocido; es el comportamiento esperado. El archivo `power_state` de sysfs puede seguir mostrando `D0` porque el kernel no actualiza ese campo al apagar por gmux.

## Solución de problemas

```bash
cat /etc/gpu-switcher/profile
cat /var/log/gpu-switcher.log
systemctl status gpu-switcher-dgpu-poweroff.service --no-pager
journalctl -u gpu-switcher-dgpu-poweroff.service -b --no-pager
```

- Si el servicio aparece como `inactive` tras actualizar la unidad, ejecuta:
  ```bash
  sudo systemctl daemon-reload
  sudo systemctl restart gpu-switcher-dgpu-poweroff.service
  ```
- Si falta el módulo `apple_gmux`, el script intenta cargarlo con `modprobe`; si no aparece `/sys/kernel/debug/apple_gmux`, el apagado no se realiza, se registra en el log y el servicio queda como `failed` (visible con `systemctl --failed`) para que el fallo no pase desapercibido.
- El apagado solo se da por bueno cuando el espacio de configuración PCI de la dGPU devuelve `0xffffffff`. Si sigue respondiendo, también se registra como error.
- Tras reiniciar, el log debe mostrar `dGPU powered off via apple_gmux`.
- `/var/log/gpu-switcher.log` rota mensualmente vía logrotate (6 copias comprimidas). También puedes abrirlo desde el menú con **Ver registro (log)**.
- El estado “Radeon ahora” distingue `encendida`, `suspendida (sin uso)`, `sin driver (apagada)` y `no detectada`; “suspendida (sin uso)” es suspensión runtime y no implica apagado por gmux.

## Desinstalación

Usa el desinstalador incluido:

```bash
cd ~/.local/share/gpu-switcher
sudo ./uninstall.sh            # conserva el código en ~/.local/share/gpu-switcher
sudo ./uninstall.sh --purge    # elimina también la copia de la app
```

`uninstall.sh` detiene la app de bandeja, elimina los componentes del sistema (helper, apagado de dGPU, unidad systemd, regla polkit, logrotate, log y configuración), quita el lanzador, autoarranque, iconos y estado del usuario, elimina el bloqueo de módulos y reconstruye el initramfs para que la Radeon vuelva a habilitarse en el siguiente reinicio. También puede indicarse el usuario explícitamente: `sudo ./uninstall.sh [--purge] <usuario>`.

Si el repo estaba clonado en otra ruta, el `--purge` solo afecta a la copia instalada en `~/.local/share/gpu-switcher`; el clon original no se toca.

## Estructura del repositorio

```text
gpu_switcher_tray.py                  App de bandeja (DBus StatusNotifierItem + menú)
gpu-switcher-helper                   Helper root: perfiles, initramfs y polkit
gpu-switcher-dgpu-off                 Apagado de la Radeon vía apple_gmux
gpu-switcher-dgpu-poweroff.service    Unidad systemd del apagado
gpu-switcher.logrotate                Rotación de /var/log/gpu-switcher.log
install.sh                            Instalador completo (sistema + usuario)
uninstall.sh                          Desinstalador (con --purge opcional)
make_icons.py                         Generador de iconos
icons/                                Iconos SVG/PNG para Cutefish/hicolor
VERSION                               Versión actual (SemVer)
CHANGELOG.md                          Historial de cambios
LICENSE                               Licencia MIT
tests/                                Pruebas unitarias y de scripts
.github/workflows/ci.yml              Integración continua (pruebas + shellcheck)
README.md                             Esta documentación
```

## Avisos

- Proyecto específico para MacBookPro14,3; otras máquinas con gmux requieren revisar la dirección PCI de la dGPU y el comportamiento del firmware.
- El apagado se hace escribiendo directamente en el debugfs de `apple_gmux`. Es la misma secuencia que usa el kernel, pero conviene mantener una copia de seguridad y probar primero el perfil Intel en un entorno controlado.
- Licencia MIT (ver `LICENSE`).
