"""Pruebas unitarias de la lógica de GPU Switcher (sin DBus ni root)."""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import gpu_switcher_tray as tray  # noqa: E402


def make_tray(state=None):
    obj = object.__new__(tray.GpuSwitcher)
    obj.state = state if state is not None else {
        "selected": "intel", "pending": None, "autostart_initialized": True,
    }
    obj.applying = False
    obj.last_error = ""
    obj._last_summary = None
    obj.confirm_reboot_until = 0.0
    obj.needs_install = False
    obj._last_icon = None
    return obj


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class ProfileAndDgpuTests(unittest.TestCase):
    def test_active_profile(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "profile")
            with mock.patch.object(tray, "SYS_PROFILE", path):
                self.assertEqual(tray.active_profile(), "radeon")
                write(path, "intel\n")
                self.assertEqual(tray.active_profile(), "intel")
                write(path, "otra\n")
                self.assertEqual(tray.active_profile(), "radeon")

    def test_find_dgpu_detects_amd_vga_not_audio_or_intel(self):
        with tempfile.TemporaryDirectory() as d:
            base = os.path.join(d, "bus", "pci", "devices")
            write(os.path.join(base, "0000:00:02.0", "vendor"), "0x8086\n")
            write(os.path.join(base, "0000:00:02.0", "class"), "0x030000\n")
            write(os.path.join(base, "0000:01:00.1", "vendor"), "0x1002\n")
            write(os.path.join(base, "0000:01:00.1", "class"), "0x040300\n")
            write(os.path.join(base, "0000:01:00.0", "vendor"), "0x1002\n")
            write(os.path.join(base, "0000:01:00.0", "class"), "0x030000\n")
            with mock.patch.dict(os.environ, {"GPU_SWITCHER_DGPU_PCI": ""}):
                self.assertEqual(tray.find_dgpu(d), os.path.join(base, "0000:01:00.0"))

    def test_find_dgpu_env_override(self):
        with mock.patch.dict(os.environ, {"GPU_SWITCHER_DGPU_PCI": "/dev/falsa"}):
            self.assertEqual(tray.find_dgpu(), "/dev/falsa")

    def test_dgpu_status(self):
        with tempfile.TemporaryDirectory() as d:
            obj = make_tray()
            with mock.patch.object(tray, "DGPU_PCI", os.path.join(d, "gpu")):
                self.assertEqual(obj.dgpu_status(), "no detectada")
                os.makedirs(os.path.join(d, "gpu"))
                self.assertEqual(obj.dgpu_status(), "sin driver (apagada)")
                write(os.path.join(d, "amd_driver", "name"), "amdgpu\n")
                os.symlink(os.path.join(d, "amd_driver"), os.path.join(d, "gpu", "driver"))
                os.makedirs(os.path.join(d, "gpu", "power"))
                write(os.path.join(d, "gpu", "power", "runtime_status"), "active\n")
                self.assertEqual(obj.dgpu_status(), "encendida")
                write(os.path.join(d, "gpu", "power", "runtime_status"), "suspended\n")
                self.assertEqual(obj.dgpu_status(), "suspendida (sin uso)")


class PendingStateTests(unittest.TestCase):
    def test_legacy_applied_at_migrates_to_pending(self):
        obj = make_tray({"selected": "intel", "applied_at": 200.0})
        with mock.patch.object(tray, "boot_time", return_value=100), \
             mock.patch.object(tray, "current_boot_id", return_value="boot-a"), \
             mock.patch.object(tray, "active_profile", return_value="intel"):
            obj._migrate_state()
        self.assertEqual(obj.state["pending"]["profile"], "intel")
        self.assertEqual(obj.state["pending"]["boot_id"], "boot-a")
        self.assertNotIn("applied_at", obj.state)

    def test_legacy_applied_at_from_previous_boot_is_discarded(self):
        obj = make_tray({"selected": "intel", "applied_at": 50.0})
        with mock.patch.object(tray, "boot_time", return_value=100), \
             mock.patch.object(tray, "current_boot_id", return_value="boot-a"), \
             mock.patch.object(tray, "active_profile", return_value="intel"):
            obj._migrate_state()
        self.assertIsNone(obj.state["pending"])

    def test_pending_from_other_boot_is_discarded(self):
        obj = make_tray({
            "selected": "intel",
            "pending": {"profile": "intel", "boot_id": "boot-viejo", "requested_at": 1},
        })
        with mock.patch.object(tray, "current_boot_id", return_value="boot-nuevo"):
            obj._migrate_state()
        self.assertIsNone(obj.state["pending"])

    def test_pending_same_boot_is_kept(self):
        obj = make_tray({
            "selected": "intel",
            "pending": {"profile": "intel", "boot_id": "boot-a", "requested_at": 1},
        })
        with mock.patch.object(tray, "current_boot_id", return_value="boot-a"):
            obj._migrate_state()
            self.assertTrue(obj.reboot_pending())
            self.assertEqual(obj.pending_profile(), "intel")

    def test_status_summary(self):
        obj = make_tray({"selected": "radeon", "pending": None})
        with mock.patch.object(tray, "active_profile", return_value="intel"), \
             mock.patch.object(tray, "current_boot_id", return_value="boot-a"):
            self.assertEqual(obj.status_summary(), "Cambio sin aplicar")
            obj.state["pending"] = {"profile": "intel", "boot_id": "boot-a", "requested_at": 1}
            self.assertEqual(obj.status_summary(), "Reiniciá para aplicar: Intel (Radeon apagada)")
            obj.applying = True
            self.assertEqual(obj.status_summary(), "Aplicando cambio…")

    def test_select_is_blocked_while_applying(self):
        obj = make_tray({"selected": "intel", "pending": None})
        obj.applying = True
        with mock.patch.object(obj, "refresh") as refresh, mock.patch.object(obj, "_save") as save:
            obj.select("radeon")
        self.assertEqual(obj.selected(), "intel")
        refresh.assert_not_called()
        save.assert_not_called()


class RebootConfirmationTests(unittest.TestCase):
    def test_request_reboot_needs_two_clicks(self):
        obj = make_tray()
        with mock.patch.object(obj, "refresh") as refresh, \
             mock.patch.object(obj, "reboot_async") as reboot, \
             mock.patch.object(tray, "send_notification") as notify:
            obj.request_reboot()
            reboot.assert_not_called()
            self.assertTrue(obj.reboot_confirming())
            refresh.assert_called_once_with(force=True)
            notify.assert_called_once()
            obj.request_reboot()
            reboot.assert_called_once()
            self.assertFalse(obj.reboot_confirming())

    def test_confirm_expires(self):
        obj = make_tray()
        with mock.patch.object(obj, "refresh"), mock.patch.object(obj, "reboot_async") as reboot, \
             mock.patch.object(tray, "send_notification"):
            obj.request_reboot()
            obj.confirm_reboot_until = 0.0
            obj.request_reboot()
            reboot.assert_not_called()
            self.assertTrue(obj.reboot_confirming())


class IconStateTests(unittest.TestCase):
    def test_icon_name_by_state(self):
        obj = make_tray()
        with mock.patch.object(tray, "active_profile", return_value="intel"), \
             mock.patch.object(tray, "current_boot_id", return_value="boot-a"):
            self.assertEqual(obj.icon_name(), tray.ICON_INTEL)
            with mock.patch.object(tray, "active_profile", return_value="radeon"):
                self.assertEqual(obj.icon_name(), tray.ICON_RADEON)
            obj.state["pending"] = {"profile": "intel", "boot_id": "boot-a", "requested_at": 1}
            self.assertEqual(obj.icon_name(), tray.ICON_PENDING)
            obj.state["pending"] = None
            obj.applying = True
            self.assertEqual(obj.icon_name(), tray.ICON_PENDING)


class MenuTests(unittest.TestCase):
    def menu_props(self, obj):
        with mock.patch.object(tray, "read_version",
                               side_effect=lambda p: "1.1.0" if p == tray.VERSION_FILE else "1.0.0"):
            return tray.DbMenu.item_props(SimpleNamespace(tray=obj))

    def test_pending_menu_shows_target_profile(self):
        obj = make_tray({
            "selected": "intel",
            "pending": {"profile": "intel", "boot_id": "boot-a", "requested_at": 1},
        })
        with mock.patch.object(tray, "active_profile", return_value="intel"), \
             mock.patch.object(tray, "current_boot_id", return_value="boot-a"):
            p = self.menu_props(obj)
        self.assertTrue(p[tray.ID_PENDING]["visible"])
        self.assertEqual(p[tray.ID_PENDING]["label"], "Al reiniciar se aplicará: Intel (Radeon apagada)")
        self.assertTrue(p[tray.ID_REBOOT]["visible"])
        self.assertEqual(p[tray.ID_REBOOT]["label"], "Reiniciar ahora para aplicar a Intel")

    def test_reboot_label_changes_when_confirming(self):
        obj = make_tray({
            "selected": "intel",
            "pending": {"profile": "radeon", "boot_id": "boot-a", "requested_at": 1},
        })
        with mock.patch.object(tray, "active_profile", return_value="radeon"), \
             mock.patch.object(tray, "current_boot_id", return_value="boot-a"), \
             mock.patch.object(tray.time, "time", return_value=100):
            obj.confirm_reboot_until = 110.0
            p = self.menu_props(obj)
        self.assertEqual(p[tray.ID_REBOOT]["label"], "¿Seguro? Pulsá de nuevo para reiniciar a Radeon")

    def test_update_item_visible_only_when_needed(self):
        obj = make_tray()
        obj.needs_install = False
        with mock.patch.object(tray, "active_profile", return_value="intel"):
            self.assertFalse(self.menu_props(obj)[tray.ID_UPDATE]["visible"])
            obj.needs_install = True
            self.assertTrue(self.menu_props(obj)[tray.ID_UPDATE]["visible"])

    def test_log_item_present(self):
        obj = make_tray()
        with mock.patch.object(tray, "active_profile", return_value="intel"):
            p = self.menu_props(obj)
        self.assertTrue(p[tray.ID_LOG]["visible"])
        self.assertTrue(p[tray.ID_LOG]["enabled"])

    def test_open_log_missing_reports_error(self):
        obj = make_tray()
        with tempfile.TemporaryDirectory() as d:
            missing = os.path.join(d, "no-existe.log")
            with mock.patch.object(tray, "LOG_FILE", missing), \
                 mock.patch.object(obj, "refresh") as refresh, \
                 mock.patch.object(tray, "send_notification") as notify:
                obj.open_log()
        self.assertTrue(obj.last_error.startswith("todavía no hay registro"))
        notify.assert_called_once()
        refresh.assert_called_once_with(force=True)

    def test_version_label(self):
        obj = make_tray()
        with mock.patch.object(tray, "active_profile", return_value="intel"):
            with mock.patch.object(tray, "read_version",
                                   side_effect=lambda p: "1.2.0" if p == tray.VERSION_FILE else "1.1.0"):
                p = tray.DbMenu.item_props(SimpleNamespace(tray=obj))
                self.assertEqual(p[tray.ID_VERSION]["label"], "GPU Switcher v1.2.0 · sistema: 1.1.0")
                self.assertFalse(p[tray.ID_VERSION]["enabled"])


class AutostartTests(unittest.TestCase):
    def test_disabled_preference_is_kept_as_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "gpu-switcher.desktop")
            with mock.patch.object(tray, "AUTOSTART_FILE", path):
                tray.set_autostart(True)
                self.assertTrue(tray.autostart_file_enabled())
                tray.set_autostart(False)
                self.assertTrue(os.path.exists(path))
                self.assertFalse(tray.autostart_file_enabled())
                with open(path) as f:
                    self.assertIn("Hidden=true", f.read())


class SystemInstallCheckTests(unittest.TestCase):
    def test_system_needs_install(self):
        with tempfile.TemporaryDirectory() as d:
            def p(name):
                return os.path.join(d, name)

            write(p("helper_src"), "h1")
            write(p("dgpu_src"), "d1")
            write(p("unit_src"), "u1")
            write(p("helper"), "h1")
            write(p("dgpu"), "d1")
            write(p("unit"), "u1")
            write(p("polkit"), "r")
            write(p("logrotate"), "l")
            write(p("ver_src"), "1.0.0\n")
            write(p("ver_sys"), "1.0.0\n")
            patches = {
                "HELPER_SRC": p("helper_src"), "HELPER": p("helper"),
                "DGPU_OFF_SRC": p("dgpu_src"), "DGPU_OFF": p("dgpu"),
                "SERVICE_UNIT_SRC": p("unit_src"), "SERVICE_UNIT": p("unit"),
                "POLKIT_RULE": p("polkit"), "LOGROTATE_FILE": p("logrotate"),
                "VERSION_FILE": p("ver_src"), "SYS_VERSION_FILE": p("ver_sys"),
            }
            with mock.patch.multiple(tray, **patches):
                self.assertFalse(tray.system_needs_install())
                write(p("helper"), "h2")
                self.assertTrue(tray.system_needs_install())
                write(p("helper"), "h1")
                write(p("ver_sys"), "0.9.0\n")
                self.assertTrue(tray.system_needs_install())
                write(p("ver_sys"), "1.0.0\n")
                os.remove(p("polkit"))
                self.assertTrue(tray.system_needs_install())


if __name__ == "__main__":
    unittest.main()
