import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("g16_usb_lan", REPO / "scripts/prepare-g16-usb-lan.py")
lan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lan)


def bash():
    windows = Path("C:/Program Files/Git/bin/bash.exe")
    return str(windows) if os.name == "nt" and windows.exists() else shutil.which("bash")


class G16USBLANTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name)

    def write(self, filename, text):
        path = self.source / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return path

    def selected_config(self):
        return "".join(f"CONFIG_PACKAGE_{name}=y\n" for name in lan.PACKAGES)

    def built_fixture(self):
        self.write(".config", self.selected_config())
        self.root = "build_dir/target-test/root-rockchip/"
        config = "".join(f"{symbol}=m\n" for symbol in lan.DRIVERS)
        self.kernel = self.write("build_dir/target-test/linux-rockchip_armv8/linux-6.6.99/.config", config)
        for module in lan.DRIVERS.values():
            self.write(self.root + f"lib/modules/6.6.99/{module}.ko", "module fixture\n")
            self.write(self.root + f"etc/modules.d/{module}", module + "\n")
        for filename in lan.FILES + ("etc/rc.d/S99usb-lan",):
            self.write(self.root + filename, "fixture\n")

    def test_overlay_is_repeatable_and_preserves_network_configuration(self):
        self.write("target/linux/rockchip/Makefile", "fixture\n")
        config = self.write("files/etc/config/network", "existing network settings\n")
        lan.prepare(self.source)
        first = {name: (self.source / "files" / name).read_bytes() for name in lan.FILES}
        lan.prepare(self.source)
        self.assertEqual(first, {name: (self.source / "files" / name).read_bytes() for name in lan.FILES})
        self.assertEqual(config.read_text(), "existing network settings\n")

    def test_required_drivers_must_be_selected_for_installation(self):
        text = self.selected_config()
        self.write(".config", text)
        lan.verify_config(self.source)
        self.write(".config", text.replace("CONFIG_PACKAGE_kmod-usb-net-rtl8152=y",
                                           "CONFIG_PACKAGE_kmod-usb-net-rtl8152=m"))
        with self.assertRaisesRegex(ValueError, "kmod-usb-net-rtl8152"):
            lan.verify_config(self.source)

    def test_verifier_requires_enabled_and_installed_modules(self):
        self.built_fixture()
        lan.verify(self.source)
        self.kernel.write_text(self.kernel.read_text().replace("CONFIG_USB_RTL8152=m", "# CONFIG_USB_RTL8152 is not set"))
        with self.assertRaisesRegex(ValueError, "CONFIG_USB_RTL8152"):
            lan.verify(self.source)
        self.kernel.write_text("".join(f"{symbol}=m\n" for symbol in lan.DRIVERS))
        (self.source / self.root / "lib/modules/6.6.99/ax88179_178a.ko").unlink()
        with self.assertRaisesRegex(ValueError, "ax88179_178a.ko"):
            lan.verify(self.source)

    def test_verifier_requires_autoload_and_boot_hook(self):
        self.built_fixture()
        autoload = self.source / self.root / "etc/modules.d/r8152"
        autoload.unlink()
        with self.assertRaisesRegex(ValueError, "autoload"):
            lan.verify(self.source)
        self.write(self.root + "etc/modules.d/r8152", "r8152\n")
        (self.source / self.root / "etc/rc.d/S99usb-lan").unlink()
        with self.assertRaisesRegex(ValueError, "S99usb-lan"):
            lan.verify(self.source)

    @unittest.skipUnless(bash(), "Bash required for mocked hotplug tests")
    def test_mocked_hotplug_lifecycle(self):
        result = subprocess.run([bash(), "tests/g16_usb_lan_lifecycle.sh"], cwd=REPO,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
