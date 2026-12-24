"""Comprobaciones de sintaxis, shellcheck y consistencia de versión."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASH_SCRIPTS = [
    "install.sh",
    "uninstall.sh",
    "gpu-switcher-helper",
    "gpu-switcher-dgpu-off",
]
PYTHON_SCRIPTS = ["gpu_switcher_tray.py", "make_icons.py"]


class ScriptTests(unittest.TestCase):
    def test_bash_syntax(self):
        for name in BASH_SCRIPTS:
            with self.subTest(script=name):
                r = subprocess.run(["bash", "-n", os.path.join(ROOT, name)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_shellcheck(self):
        if shutil.which("shellcheck") is None:
            self.skipTest("shellcheck no está instalado")
        paths = [os.path.join(ROOT, n) for n in BASH_SCRIPTS]
        r = subprocess.run(["shellcheck", *paths], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_python_syntax(self):
        for name in PYTHON_SCRIPTS:
            with self.subTest(script=name):
                r = subprocess.run([sys.executable, "-m", "py_compile", os.path.join(ROOT, name)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_missing_python_dependency_message(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "dbus.py"), "w") as f:
                f.write("raise ImportError('dependencia simulada')\n")
            env = os.environ.copy()
            env["PYTHONPATH"] = d + os.pathsep + env.get("PYTHONPATH", "")
            r = subprocess.run([sys.executable, os.path.join(ROOT, "gpu_switcher_tray.py")],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env=env, timeout=20)
        self.assertEqual(r.returncode, 1)
        self.assertIn("faltan dependencias de Python", r.stderr)
        self.assertIn("python3-dbus", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_state_icons_exist(self):
        for name in ("gpu-switcher", "gpu-switcher-intel", "gpu-switcher-radeon",
                     "gpu-switcher-pending"):
            for rel in ("Cutefish/apps/scalable/%s.svg" % name,
                        "Cutefish/apps/22/%s.png" % name,
                        "hicolor/scalable/apps/%s.svg" % name,
                        "hicolor/48x48/apps/%s.png" % name):
                with self.subTest(icon=rel):
                    self.assertTrue(os.path.isfile(os.path.join(ROOT, "icons", rel)), rel)

    def test_version_matches_changelog(self):
        with open(os.path.join(ROOT, "VERSION")) as f:
            version = f.read().strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        with open(os.path.join(ROOT, "CHANGELOG.md")) as f:
            changelog = f.read()
        found = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.M)
        self.assertTrue(found, "CHANGELOG sin versiones")
        self.assertEqual(found[0], version, "VERSION y la última entrada del CHANGELOG no coinciden")


if __name__ == "__main__":
    unittest.main()
