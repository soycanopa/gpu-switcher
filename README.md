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

- Icono en la bandeja con el estado actual de la Radeon y del perfil configurado.
- Cambio entre perfiles y aviso de “reiniciar para aplicar”.
- Helper privilegiado ejecutado mediante `pkexec`; la app de usuario nunca se ejecuta como root.
- Perfil Intel:
  - Escribe `/etc/modprobe.d/zz-gpu-switcher.conf` bloqueando `amdgpu` y `radeon`.
  - Reconstruye el initramfs con `update-initramfs -u -k all`.
  - Activa `gpu-switcher-dgpu-poweroff.service`, que apaga la dGPU al arrancar mediante el puerto `0x50` de `apple_gmux`.
- Perfil Radeon: elimina el bloqueo de módulos y reconstruye el initramfs.
- Opción “Iniciar con el sistema” mediante autoarranque XDG.
- Instalador desatendido para los componentes del sistema y del usuario.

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

1. Instala `/usr/local/libexec/gpu-switcher-helper` y `/usr/local/libexec/gpu-switcher-dgpu-off`.
2. Instala la unidad `/etc/systemd/system/gpu-switcher-dgpu-poweroff.service`.
3. Crea la regla polkit `/etc/polkit-1/rules.d/49-gpu-switcher.rules` para autorizar únicamente al helper.
4. Crea el lanzador `~/.local/bin/gpu-switcher-tray` y el autoarranque `~/.config/autostart/gpu-switcher.desktop`.
5. Activa el perfil inicial **Intel** y reconstruye el initramfs.

Si el repositorio se clona en otra ruta, `install.sh` copia la app a `~/.local/share/gpu-switcher` antes de instalar. También se puede ejecutar con `sudo ./install.sh [usuario]` si se necesita indicar el usuario de escritorio explícitamente.

## Uso

Al iniciar sesión aparece el icono de GPU Switcher en la bandeja. El menú permite:

- Seleccionar **Intel** o **Radeon**.
- Ver el estado actual de la Radeon.
- Pulsar **Aplicar cambio (requiere reiniciar)**.
- Reiniciar inmediatamente cuando haya un cambio pendiente.
- Activar o desactivar **Iniciar con el sistema**.
- Salir de la app.

El estado seleccionado se guarda en `~/.config/gpu-switcher/state.json`; el perfil activo del sistema está en `/etc/gpu-switcher/profile`.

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
- Si falta el módulo `apple_gmux`, el script intenta cargarlo con `modprobe`; si no aparece `/sys/kernel/debug/apple_gmux`, el apagado no se realiza y se registra en el log.
- Tras reiniciar, el log debe mostrar `dGPU powered off via apple_gmux`.

## Desinstalación

```bash
systemctl --user disable --now gpu-switcher-tray.service 2>/dev/null || true
rm -f ~/.config/autostart/gpu-switcher.desktop \
      ~/.local/bin/gpu-switcher-tray
rm -rf ~/.local/share/gpu-switcher ~/.config/gpu-switcher
rm -f ~/.local/share/icons/Cutefish/apps/scalable/gpu-switcher.svg \
      ~/.local/share/icons/Cutefish/apps/22/gpu-switcher.png \
      ~/.local/share/icons/Cutefish/apps@2x/22/gpu-switcher.png \
      ~/.local/share/icons/Cutefish/apps@3x/22/gpu-switcher.png
rm -f ~/.local/share/icons/hicolor/*/apps/gpu-switcher.*
sudo systemctl disable --now gpu-switcher-dgpu-poweroff.service
sudo rm -f /etc/systemd/system/gpu-switcher-dgpu-poweroff.service \
           /usr/local/libexec/gpu-switcher-helper \
           /usr/local/libexec/gpu-switcher-dgpu-off \
           /etc/polkit-1/rules.d/49-gpu-switcher.rules \
           /etc/modprobe.d/zz-gpu-switcher.conf
sudo rm -rf /etc/gpu-switcher
sudo systemctl daemon-reload
sudo update-initramfs -u -k all
```

Si clonaste el repositorio en `~/.local/share/gpu-switcher`, el `rm -rf` anterior también elimina esa copia; guarda antes cualquier cambio propio.

## Estructura del repositorio

```text
gpu_switcher_tray.py                  App de bandeja (DBus StatusNotifierItem + menú)
gpu-switcher-helper                   Helper root: perfiles, initramfs y polkit
gpu-switcher-dgpu-off                 Apagado de la Radeon vía apple_gmux
gpu-switcher-dgpu-poweroff.service    Unidad systemd del apagado
install.sh                            Instalador completo (sistema + usuario)
make_icons.py                         Generador de iconos
icons/                                Iconos SVG/PNG para Cutefish/hicolor
README.md                             Esta documentación
```

## Avisos

- Proyecto específico para MacBookPro14,3; otras máquinas con gmux requieren revisar la dirección PCI de la dGPU y el comportamiento del firmware.
- El apagado se hace escribiendo directamente en el debugfs de `apple_gmux`. Es la misma secuencia que usa el kernel, pero conviene mantener una copia de seguridad y probar primero el perfil Intel en un entorno controlado.
- No se distribuye una licencia explícita en este repositorio.
