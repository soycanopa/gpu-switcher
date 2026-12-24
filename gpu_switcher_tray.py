#!/usr/bin/python3
"""GPU Switcher: menubar (StatusNotifierItem) app to choose the boot GPU profile.

Runs as the desktop user.  System changes are delegated to
/usr/local/libexec/gpu-switcher-helper (run through pkexec; a polkit rule
authorises only that helper for the desktop user).
"""
import os
import sys
import json
import time
import signal
import subprocess
import threading

try:
    import dbus
    import dbus.service
    import dbus.mainloop.glib
    from gi.repository import GLib
except ImportError as exc:
    sys.stderr.write(
        "GPU Switcher: faltan dependencias de Python (%s).\n"
        "Instálalas con: sudo apt install python3-dbus python3-gi gir1.2-glib-2.0\n"
        % exc
    )
    sys.exit(1)

STATE_DIR = os.path.expanduser("~/.config/gpu-switcher")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
SYS_PROFILE = "/etc/gpu-switcher/profile"
HELPER = "/usr/local/libexec/gpu-switcher-helper"
DGPU_OFF = "/usr/local/libexec/gpu-switcher-dgpu-off"
SERVICE_UNIT = "/etc/systemd/system/gpu-switcher-dgpu-poweroff.service"
POLKIT_RULE = "/etc/polkit-1/rules.d/49-gpu-switcher.rules"
LOGROTATE_FILE = "/etc/logrotate.d/gpu-switcher"
SYS_VERSION_FILE = "/etc/gpu-switcher/version"
LOG_FILE = "/var/log/gpu-switcher.log"
INSTALLER = os.path.expanduser("~/.local/share/gpu-switcher/install.sh")

DGPU_PCI_FALLBACK = "/sys/bus/pci/devices/0000:01:00.0"
BOOT_ID_FILE = "/proc/sys/kernel/random/boot_id"

INSTANCE_NAME = "io.github.soycanopa.GpuSwitcher"
ICON_NAME = "gpu-switcher"
ICON_INTEL = "gpu-switcher-intel"
ICON_RADEON = "gpu-switcher-radeon"
ICON_PENDING = "gpu-switcher-pending"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ICONS_SRC = os.path.join(SCRIPT_DIR, "icons")
ICONS_DEST = os.path.expanduser("~/.local/share/icons")
HELPER_SRC = os.path.join(SCRIPT_DIR, "gpu-switcher-helper")
DGPU_OFF_SRC = os.path.join(SCRIPT_DIR, "gpu-switcher-dgpu-off")
SERVICE_UNIT_SRC = os.path.join(SCRIPT_DIR, "gpu-switcher-dgpu-poweroff.service")
VERSION_FILE = os.path.join(SCRIPT_DIR, "VERSION")

AUTOSTART_FILE = os.path.expanduser("~/.config/autostart/gpu-switcher.desktop")
TRAY_WRAPPER = os.path.expanduser("~/.local/bin/gpu-switcher-tray")

AUTOSTART_DESKTOP = """[Desktop Entry]
Type=Application
Name=GPU Switcher
Name[es]=Selector de GPU
Comment=Icono en la barra para elegir la GPU de arranque (Intel / Radeon)
Exec=%s
Icon=%s
Terminal=false
X-GNOME-Autostart-enabled=true
Categories=Utility;System;
""" % (TRAY_WRAPPER, ICON_NAME)

# Preferencia explícita de autoarranque desactivado: el instalador la respeta
# en reinstalaciones en lugar de volver a activarlo.
AUTOSTART_DESKTOP_DISABLED = AUTOSTART_DESKTOP.replace(
    "X-GNOME-Autostart-enabled=true",
    "X-GNOME-Autostart-enabled=false\nHidden=true",
)

# menu ids
(ID_INTEL, ID_RADEON, ID_SEP1, ID_NOW, ID_BOOT, ID_PENDING, ID_SEP2,
 ID_APPLY, ID_ERROR, ID_REBOOT, ID_SEP3, ID_QUIT,
 ID_AUTOSTART, ID_SEP4) = range(10, 24)
(ID_UPDATE, ID_VERSION, ID_LOG) = range(24, 27)

HELPER_LAST_ERROR = [""]


def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception:
        return None


def read_version(path):
    return read_text(path) or ""


def files_equal(a, b):
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def system_needs_install():
    """True si los componentes instalados no coinciden con los del repo."""
    for src, dst in ((HELPER_SRC, HELPER), (DGPU_OFF_SRC, DGPU_OFF),
                     (SERVICE_UNIT_SRC, SERVICE_UNIT)):
        if not files_equal(src, dst):
            return True
    if not (os.path.exists(POLKIT_RULE) and os.path.exists(LOGROTATE_FILE)):
        return True
    return read_version(VERSION_FILE) != read_version(SYS_VERSION_FILE)


def find_dgpu(sys_root="/sys"):
    """Localiza la GPU dedicada AMD por sysfs (vendor 0x1002 + clase VGA/3D)."""
    override = os.environ.get("GPU_SWITCHER_DGPU_PCI")
    if override:
        return override
    base = os.path.join(sys_root, "bus", "pci", "devices")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    for name in names:
        dev = os.path.join(base, name)
        vendor = (read_text(os.path.join(dev, "vendor")) or "").lower()
        cls = (read_text(os.path.join(dev, "class")) or "").lower()
        if vendor == "0x1002" and cls.startswith("0x0300"):
            return dev
    return os.path.join(base, "0000:01:00.0")


DGPU_PCI = find_dgpu()


def boot_time():
    try:
        for line in open("/proc/stat"):
            if line.startswith("btime "):
                return int(line.split()[1])
    except Exception:
        pass
    return 0


def current_boot_id():
    """Identificador único del arranque actual (vacío si no está disponible)."""
    return read_text(BOOT_ID_FILE) or ""


def profile_label(profile):
    return "Intel (Radeon apagada)" if profile == "intel" else "Radeon habilitada"


def profile_short(profile):
    return "Intel" if profile == "intel" else "Radeon"


def active_profile():
    """Profile currently installed on disk ('intel' or 'radeon')."""
    p = read_text(SYS_PROFILE)
    if p in ("intel", "radeon"):
        return p
    return "radeon"  # unconfigured: current kernel cmdline loads amdgpu


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)


def send_notification(summary, body, urgency=1):
    """Muestra una notificación de escritorio; si no hay servidor, no falla."""
    try:
        bus = dbus.SessionBus()
        obj = bus.get_object("org.freedesktop.Notifications", "/org/freedesktop/Notifications")
        obj.Notify("GPU Switcher", dbus.UInt32(0), ICON_NAME, summary, body,
                   dbus.Array([], signature="s"),
                   dbus.Dictionary({"urgency": dbus.Byte(urgency)}, signature="sv"),
                   dbus.Int32(-1),
                   dbus_interface="org.freedesktop.Notifications")
    except Exception:
        pass


def ensure_icons():
    """Copy the bundled white icon into the user's icon theme overlay.

    Cutefish's SNI implementation only uses IconName (no IconPixmap); the
    default theme's video-display icon is dark and vanishes on the dark panel,
    so we ship our own icon under ~/.local/share/icons.
    """
    if not os.path.isdir(ICONS_SRC):
        return False
    changed = False
    for dirpath, _dirs, files in os.walk(ICONS_SRC):
        for fn in files:
            src = os.path.join(dirpath, fn)
            rel = os.path.relpath(src, ICONS_SRC)
            dst = os.path.join(ICONS_DEST, rel)
            try:
                with open(src, "rb") as f:
                    data = f.read()
                try:
                    with open(dst, "rb") as f:
                        if f.read() == data:
                            continue
                except OSError:
                    pass
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                tmp = dst + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, dst)
                changed = True
            except OSError:
                pass
    return changed


def autostart_file_enabled():
    txt = read_text(AUTOSTART_FILE)
    if txt is None:
        return False
    if "Hidden=true" in txt or "X-GNOME-Autostart-enabled=false" in txt:
        return False
    return True


def autostart_enabled():
    """True if the app will start with the session (XDG autostart entry).

    cutefish-session reads ~/.config/autostart/*.desktop at login, which is
    the same mechanism the desktop's own helpers use.
    """
    return autostart_file_enabled()


def set_autostart(enabled):
    """Enable/disable starting with the session. No root needed."""
    os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
    tmp = AUTOSTART_FILE + ".tmp"
    with open(tmp, "w") as f:
        f.write(AUTOSTART_DESKTOP if enabled else AUTOSTART_DESKTOP_DISABLED)
    os.replace(tmp, AUTOSTART_FILE)


def to_variant(v):
    if isinstance(v, bool):
        return dbus.Boolean(v)
    if isinstance(v, int):
        return dbus.Int32(v)
    return dbus.String(v)


class GpuSwitcher(dbus.service.Object):
    IFACE = "org.kde.StatusNotifierItem"

    def __init__(self, bus, path):
        super().__init__(bus, path)
        self.bus = bus
        self.state = load_state()
        if self.state.get("selected") not in ("intel", "radeon"):
            self.state["selected"] = active_profile()
        self._migrate_state()
        self.applying = False
        self.last_error = ""
        self._last_summary = None
        self.confirm_reboot_until = 0.0
        self.needs_install = system_needs_install()
        self._last_icon = None
        if not self.state.get("autostart_initialized"):
            try:
                set_autostart(True)
            except Exception:
                pass
            self.state["autostart_initialized"] = True
        self._save()

    # ---------- helpers ----------
    def _save(self):
        save_state(self.state)

    def _migrate_state(self):
        """Normaliza el estado y descarta cambios pendientes de arranques viejos."""
        st = self.state
        if "pending" not in st:
            legacy = float(st.pop("applied_at", 0) or 0)
            if legacy > boot_time():
                st["pending"] = {
                    "profile": active_profile(),
                    "boot_id": current_boot_id(),
                    "requested_at": legacy,
                }
            else:
                st["pending"] = None
        st.pop("applied_at", None)
        p = st.get("pending")
        if not isinstance(p, dict) or p.get("profile") not in ("intel", "radeon"):
            st["pending"] = None
        elif not self._pending_is_current(p):
            st["pending"] = None

    @staticmethod
    def _pending_is_current(pending):
        bid = current_boot_id()
        if bid:
            return pending.get("boot_id") == bid
        # Sin boot_id legible: se conserva el criterio antiguo basado en btime.
        return float(pending.get("requested_at", 0)) > boot_time()

    def selected(self):
        return self.state.get("selected", active_profile())

    def pending(self):
        p = self.state.get("pending")
        if isinstance(p, dict) and p.get("profile") in ("intel", "radeon"):
            return p
        return None

    def pending_profile(self):
        p = self.pending()
        return p.get("profile") if p else None

    def reboot_pending(self):
        p = self.pending()
        return bool(p) and self._pending_is_current(p)

    def dgpu_status(self):
        if not os.path.exists(DGPU_PCI):
            return "no detectada"
        if not os.path.exists(os.path.join(DGPU_PCI, "driver")):
            return "sin driver (apagada)"
        st = read_text(os.path.join(DGPU_PCI, "power", "runtime_status")) or "?"
        if st == "active":
            return "encendida"
        if st == "suspended":
            return "suspendida (sin uso)"
        return st

    def status_summary(self):
        if self.applying:
            return "Aplicando cambio…"
        if self.reboot_pending():
            return "Reiniciá para aplicar: " + profile_label(self.pending_profile())
        act = active_profile()
        if self.selected() != act:
            return "Cambio sin aplicar"
        return profile_label(act)

    def icon_name(self):
        if self.applying or self.reboot_pending():
            return ICON_PENDING
        return ICON_INTEL if active_profile() == "intel" else ICON_RADEON

    # ---------- SNI properties ----------
    def props(self):
        return {
            "Category": dbus.String("SystemServices"),
            "Id": dbus.String("gpu-switcher"),
            "Title": dbus.String("GPU Switcher"),
            "Status": dbus.String("Active"),
            "WindowId": dbus.Int32(0),
            "IconName": dbus.String(self.icon_name()),
            "IconPixmap": dbus.Array([], signature="(iiay)"),
            "OverlayIconName": dbus.String(""),
            "OverlayIconPixmap": dbus.Array([], signature="(iiay)"),
            "AttentionIconName": dbus.String(""),
            "AttentionIconPixmap": dbus.Array([], signature="(iiay)"),
            "AttentionMovieName": dbus.String(""),
            "ToolTip": dbus.Struct(
                (dbus.String(""), dbus.Array([], signature="(iiay)"),
                 dbus.String("GPU Switcher"), dbus.String(self.status_summary())),
                signature="sa(iiay)ss"),
            "ItemIsMenu": dbus.Boolean(True),
            "Menu": dbus.ObjectPath("/Menu"),
        }

    def emit_props_changed(self, names):
        allp = self.props()
        changed = {n: allp[n] for n in names if n in allp}
        self.PropertiesChanged(self.IFACE, dbus.Dictionary(changed, signature="sv"),
                               dbus.Array([], signature="s"))

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, interface, name):
        p = self.props()
        if name in p:
            return p[name]
        raise dbus.exceptions.DBusException("org.freedesktop.DBus.Error.InvalidArgs",
                                            "No such property %s" % name)

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        return dbus.Dictionary(self.props(), signature="sv")

    @dbus.service.signal("org.freedesktop.DBus.Properties", signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        pass

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ssv")
    def Set(self, interface, name, value):
        pass

    # ---------- SNI methods ----------
    @dbus.service.method(IFACE, in_signature="ii", out_signature="")
    def ContextMenu(self, x, y):
        pass

    @dbus.service.method(IFACE, in_signature="ii", out_signature="")
    def Activate(self, x, y):
        pass

    @dbus.service.method(IFACE, in_signature="ii", out_signature="")
    def SecondaryActivate(self, x, y):
        pass

    @dbus.service.method(IFACE, in_signature="is", out_signature="")
    def Scroll(self, delta, orientation):
        pass

    @dbus.service.signal(IFACE, signature="")
    def NewIcon(self):
        pass

    @dbus.service.signal(IFACE, signature="s")
    def NewStatus(self, status):
        pass

    @dbus.service.signal(IFACE, signature="s")
    def NewTitle(self, title):
        pass

    @dbus.service.signal(IFACE, signature="")
    def NewToolTip(self):
        pass

    @dbus.service.signal(IFACE, signature="")
    def NewMenu(self):
        pass

    # ---------- actions ----------
    def refresh(self, force=False):
        self.needs_install = system_needs_install()
        summary = self.status_summary()
        icon = self.icon_name()
        changed = []
        if force or summary != self._last_summary:
            self._last_summary = summary
            changed.append("ToolTip")
        if icon != self._last_icon:
            if self._last_icon is not None:
                changed.append("IconName")
                self.NewIcon()
            self._last_icon = icon
        if changed:
            self.emit_props_changed(changed)
        if "ToolTip" in changed:
            self.NewToolTip()
        if menu is not None:
            menu.refresh_if_changed(force=force)

    def select(self, profile):
        if self.applying:
            return
        if self.selected() != profile:
            self.state["selected"] = profile
            self.last_error = ""
            self.confirm_reboot_until = 0.0
            self._save()
            self.refresh()

    def apply_async(self, install_only=False):
        if self.applying:
            return
        profile = self.selected()
        self.applying = True
        self.last_error = ""
        self.refresh(force=True)

        def work():
            r = 0
            # Si falta la parte del sistema o no coincide con la del repo,
            # pedir una sola vez la contraseña y ejecutar install.sh como root.
            if install_only or system_needs_install():
                r = run_pkexec(["pkexec", INSTALLER])
            if r == 0 and not install_only:
                r = run_helper("apply", profile)

            def done():
                self.applying = False
                if r == 0:
                    if not install_only:
                        self.state["pending"] = {
                            "profile": profile,
                            "boot_id": current_boot_id(),
                            "requested_at": time.time(),
                        }
                        self.state.pop("applied_at", None)
                        self.confirm_reboot_until = 0.0
                        self._save()
                        send_notification(
                            "Cambio aplicado",
                            "Reiniciá el equipo para arrancar con %s." % profile_label(profile),
                        )
                    else:
                        send_notification(
                            "GPU Switcher actualizado",
                            "Componentes del sistema actualizados a la versión %s."
                            % (read_version(VERSION_FILE) or "?"),
                        )
                    self.last_error = ""
                else:
                    msg = HELPER_LAST_ERROR[0]
                    if not msg:
                        if r == 126:
                            msg = "cancelado"
                        elif r == 127:
                            msg = "no autorizado"
                        else:
                            msg = "falló la operación (código %d)" % r
                    self.last_error = msg
                    send_notification("GPU Switcher: error", msg, urgency=2)
                self.refresh(force=True)
                return False
            GLib.idle_add(done)

        threading.Thread(target=work, daemon=True).start()

    def open_log(self):
        if not os.path.exists(LOG_FILE):
            msg = "todavía no hay registro (%s no existe)" % LOG_FILE
            self.last_error = msg
            send_notification("GPU Switcher", msg)
            self.refresh(force=True)
            return
        if not os.access(LOG_FILE, os.R_OK):
            msg = "sin permiso para leer %s" % LOG_FILE
            self.last_error = msg
            send_notification("GPU Switcher: error", msg, urgency=2)
            self.refresh(force=True)
            return
        try:
            subprocess.Popen(["xdg-open", LOG_FILE], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except Exception as e:
            msg = "no se pudo abrir el registro: %s" % e
            self.last_error = msg
            send_notification("GPU Switcher: error", msg, urgency=2)
            self.refresh(force=True)

    def reboot_confirming(self):
        return time.time() <= self.confirm_reboot_until

    def request_reboot(self):
        """Reinicia solo tras un segundo clic de confirmación (15 s)."""
        if self.applying:
            return
        if self.reboot_confirming():
            self.confirm_reboot_until = 0.0
            self.reboot_async()
            return
        self.confirm_reboot_until = time.time() + 15
        self.refresh(force=True)
        send_notification(
            "Confirmar reinicio",
            "Abrí el menú y pulsá de nuevo 'Reiniciar ahora' en los próximos 15 segundos.",
        )

    def reboot_async(self):
        def work():
            rc = 1
            msg = ""
            try:
                p = subprocess.run(["systemctl", "reboot"], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, timeout=20)
                rc = p.returncode
                if rc != 0:
                    lines = [l.strip() for l in ((p.stderr or "") + "\n" + (p.stdout or "")).splitlines() if l.strip()]
                    msg = lines[-1] if lines else "systemctl reboot falló (código %d)" % rc
            except Exception as e:
                msg = str(e)

            if rc != 0:
                def done():
                    self.last_error = "no se pudo reiniciar: " + msg
                    send_notification("GPU Switcher: error", self.last_error, urgency=2)
                    self.refresh(force=True)
                    return False
                GLib.idle_add(done)

        threading.Thread(target=work, daemon=True).start()

    def on_click(self, item_id):
        if item_id == ID_INTEL:
            self.select("intel")
        elif item_id == ID_RADEON:
            self.select("radeon")
        elif item_id == ID_APPLY:
            if not self.applying and self.selected() != active_profile():
                self.apply_async()
        elif item_id == ID_UPDATE:
            if not self.applying and self.needs_install:
                self.apply_async(install_only=True)
        elif item_id == ID_AUTOSTART:
            set_autostart(not autostart_enabled())
            self.refresh(force=True)
        elif item_id == ID_LOG:
            self.open_log()
        elif item_id == ID_REBOOT:
            self.request_reboot()
        elif item_id == ID_QUIT:
            if not self.applying:
                GLib.timeout_add(50, lambda: (loop.quit() or False))


def run_pkexec(argv, timeout=1800):
    """Run a command through pkexec and record the last error line.

    Uses its own process group so a timeout also stops update-initramfs
    instead of leaving the privileged helper running in the background.
    """
    last = ""
    rc = 1
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True)
        try:
            out, err = p.communicate(timeout=timeout)
            rc = p.returncode
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGTERM)
                out, err = p.communicate(timeout=5)
            except Exception:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except Exception:
                    pass
                out, err = p.communicate()
            rc = 124
            last = "tiempo de espera agotado; puede que update-initramfs siga en segundo plano"
        if rc != 0 and not last:
            lines = [l.strip() for l in ((err or "") + "\n" + (out or "")).splitlines() if l.strip()]
            if lines:
                last = lines[-1]
            if last.startswith("ERROR:"):
                last = last[6:].strip()
    except Exception as e:
        last = str(e)
    HELPER_LAST_ERROR[0] = last
    return rc


def run_helper(*args):
    return run_pkexec(["pkexec", HELPER] + list(args))


class DbMenu(dbus.service.Object):
    IFACE = "com.canonical.dbusmenu"

    def __init__(self, bus, path, tray):
        super().__init__(bus, path)
        self.tray = tray
        self.revision = 1
        self._last_key = None

    # ---------- properties ----------
    def props(self):
        return {
            "Version": dbus.UInt32(3),
            "TextDirection": dbus.String("ltr"),
            "Status": dbus.String("normal"),
            "IconThemePath": dbus.Array([], signature="s"),
        }

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, interface, name):
        p = self.props()
        if name in p:
            return p[name]
        raise dbus.exceptions.DBusException("org.freedesktop.DBus.Error.InvalidArgs", "No such property")

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        return dbus.Dictionary(self.props(), signature="sv")

    @dbus.service.signal("org.freedesktop.DBus.Properties", signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        pass

    # ---------- menu model ----------
    def item_props(self):
        t = self.tray
        sel = t.selected()
        act = active_profile()
        pending_reboot = t.reboot_pending()
        p = {}
        p[ID_INTEL] = {
            "label": ("● " if sel == "intel" else "○ ") + "Intel — Radeon apagada (recomendado)",
            "type": "standard",
            "toggle-type": "radio",
            "toggle-state": 1 if sel == "intel" else 0,
            "enabled": not t.applying,
            "visible": True,
        }
        p[ID_RADEON] = {
            "label": ("● " if sel == "radeon" else "○ ") + "Radeon — habilitada",
            "type": "standard",
            "toggle-type": "radio",
            "toggle-state": 1 if sel == "radeon" else 0,
            "enabled": not t.applying,
            "visible": True,
        }
        p[ID_SEP1] = {"type": "separator", "visible": True}
        p[ID_NOW] = {
            "label": "Radeon ahora: " + t.dgpu_status(),
            "type": "standard",
            "enabled": False,
            "visible": True,
        }
        p[ID_BOOT] = {
            "label": "Arranque configurado: " + profile_label(act),
            "type": "standard",
            "enabled": False,
            "visible": True,
        }
        pend = t.pending_profile() if pending_reboot else None
        p[ID_PENDING] = {
            "label": ("Al reiniciar se aplicará: " + profile_label(pend)) if pend else "",
            "type": "standard",
            "enabled": False,
            "visible": pending_reboot,
        }
        p[ID_SEP2] = {"type": "separator", "visible": True}
        if t.applying:
            apply_label = "Aplicando… (puede tardar varios minutos)"
        elif sel != act:
            apply_label = "Aplicar cambio (requiere reiniciar)"
        else:
            apply_label = "Cambio aplicado"
        p[ID_APPLY] = {
            "label": apply_label,
            "type": "standard",
            "enabled": (not t.applying) and sel != act,
            "visible": True,
        }
        err = t.last_error if not t.applying else ""
        p[ID_ERROR] = {
            "label": ("Error: " + err) if err else "",
            "type": "standard",
            "enabled": False,
            "visible": bool(err),
        }
        target = (" a " + profile_short(pend)) if pend else ""
        if t.reboot_confirming():
            reboot_label = "¿Seguro? Pulsá de nuevo para reiniciar" + target
        else:
            reboot_label = "Reiniciar ahora para aplicar" + target
        p[ID_REBOOT] = {
            "label": reboot_label,
            "type": "standard",
            "enabled": not t.applying,
            "visible": pending_reboot,
        }
        p[ID_UPDATE] = {
            "label": "Instalar/actualizar componentes del sistema (pide contraseña)",
            "type": "standard",
            "enabled": not t.applying,
            "visible": bool(getattr(t, "needs_install", False)),
        }
        p[ID_LOG] = {
            "label": "Ver registro (log)",
            "type": "standard",
            "enabled": True,
            "visible": True,
        }
        repo_ver = read_version(VERSION_FILE) or "?"
        sys_ver = read_version(SYS_VERSION_FILE) or "no instalada"
        if sys_ver == repo_ver:
            ver_label = "GPU Switcher v" + repo_ver
        else:
            ver_label = "GPU Switcher v%s · sistema: %s" % (repo_ver, sys_ver)
        p[ID_VERSION] = {
            "label": ver_label,
            "type": "standard",
            "enabled": False,
            "visible": True,
        }
        p[ID_SEP3] = {"type": "separator", "visible": pending_reboot}
        auto = autostart_enabled()
        p[ID_AUTOSTART] = {
            "label": ("\u2713 " if auto else "    ") + "Iniciar con el sistema",
            "type": "standard",
            "toggle-type": "checkbox",
            "toggle-state": 1 if auto else 0,
            "enabled": True,
            "visible": True,
        }
        p[ID_SEP4] = {"type": "separator", "visible": True}
        p[ID_QUIT] = {
            "label": "Salir",
            "type": "standard",
            "enabled": not t.applying,
            "visible": True,
        }
        return p

    def layout(self):
        p = self.item_props()

        def node(i):
            d = {k: to_variant(v) for k, v in p[i].items()}
            return dbus.Struct((dbus.Int32(i), dbus.Dictionary(d, signature="sv"),
                                dbus.Array([], signature="v")), signature="ia{sv}av")

        ids = [ID_INTEL, ID_RADEON, ID_SEP1, ID_NOW, ID_BOOT]
        if p[ID_PENDING]["visible"]:
            ids.append(ID_PENDING)
        ids += [ID_SEP2, ID_APPLY]
        if p[ID_ERROR]["visible"]:
            ids.append(ID_ERROR)
        if p[ID_UPDATE]["visible"]:
            ids.append(ID_UPDATE)
        if p[ID_REBOOT]["visible"]:
            ids += [ID_REBOOT, ID_SEP3]
        ids += [ID_AUTOSTART, ID_LOG, ID_VERSION, ID_SEP4, ID_QUIT]
        kids = [node(i) for i in ids]
        return dbus.Struct((dbus.Int32(0), dbus.Dictionary({}, signature="sv"),
                            dbus.Array(kids, signature="v")), signature="ia{sv}av")

    def refresh_if_changed(self, force=False):
        p = self.item_props()
        key = json.dumps(p, sort_keys=True, ensure_ascii=False)
        if force or key != self._last_key:
            self._last_key = key
            self.revision += 1
            self.LayoutUpdated(dbus.UInt32(self.revision), dbus.Int32(0))

    # ---------- DBusMenu methods ----------
    @dbus.service.method(IFACE, in_signature="iias", out_signature="u(ia{sv}av)")
    def GetLayout(self, parentId, recursionDepth, propertyNames):
        return dbus.UInt32(self.revision), self.layout()

    @dbus.service.method(IFACE, in_signature="aias", out_signature="a(ia{sv})")
    def GetGroupProperties(self, ids, propertyNames):
        p = self.item_props()
        out = []
        for i in ids:
            i = int(i)
            if i in p:
                d = {k: to_variant(v) for k, v in p[i].items()}
                out.append(dbus.Struct((dbus.Int32(i), dbus.Dictionary(d, signature="sv")),
                                       signature="ia{sv}"))
        return dbus.Array(out, signature="(ia{sv})")

    @dbus.service.method(IFACE, in_signature="is", out_signature="v")
    def GetProperty(self, id, name):
        p = self.item_props()
        return to_variant(p.get(int(id), {}).get(name, ""))

    @dbus.service.method(IFACE, in_signature="isvu", out_signature="")
    def Event(self, id, eventId, data, timestamp):
        if eventId == "clicked":
            self.tray.on_click(int(id))

    @dbus.service.method(IFACE, in_signature="a(isvu)", out_signature="ai")
    def EventGroup(self, events):
        errs = []
        for ev in events:
            try:
                if ev[1] == "clicked":
                    self.tray.on_click(int(ev[0]))
            except Exception:
                errs.append(dbus.Int32(int(ev[0])))
        return dbus.Array(errs, signature="i")

    @dbus.service.method(IFACE, in_signature="i", out_signature="b")
    def AboutToShow(self, id):
        return dbus.Boolean(False)

    @dbus.service.method(IFACE, in_signature="ai", out_signature="abai")
    def AboutToShowGroup(self, ids):
        return dbus.Boolean(False), dbus.Array([], signature="i")

    @dbus.service.signal(IFACE, signature="a(ia{sv})a(ias)")
    def ItemsPropertiesUpdated(self, updated, removed):
        pass

    @dbus.service.signal(IFACE, signature="ui")
    def LayoutUpdated(self, revision, parent):
        pass

    @dbus.service.signal(IFACE, signature="iu")
    def ItemActivationRequested(self, id, timestamp):
        pass


loop = None
menu = None
tray = None


def main():
    global loop, menu, tray
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    try:
        instance = dbus.service.BusName(INSTANCE_NAME, bus, do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        return 0  # already running

    pid = os.getpid()
    wellknown = "org.kde.StatusNotifierItem-%d-1" % pid
    bus_name = dbus.service.BusName(wellknown, bus)
    icons_changed = ensure_icons()
    tray = GpuSwitcher(bus, "/StatusNotifierItem")
    menu = DbMenu(bus, "/Menu", tray)
    tray.refresh(force=True)
    if icons_changed:
        tray.NewIcon()

    watcher = bus.get_object("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher")
    err = None
    for _ in range(30):
        try:
            watcher.RegisterStatusNotifierItem(wellknown, dbus_interface="org.kde.StatusNotifierWatcher")
            err = None
            break
        except Exception as e:
            err = e
            time.sleep(0.5)
    if err is not None:
        print("register failed:", err, file=sys.stderr)
        return 1

    GLib.timeout_add_seconds(2, lambda: (tray.refresh(), True)[1])
    loop = GLib.MainLoop()
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
