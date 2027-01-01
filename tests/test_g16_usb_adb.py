import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("g16_usb", REPO / "scripts/prepare-g16-usb-adb.py")
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)


def bash():
    command = shutil.which("bash")
    windows = Path("C:/Program Files/Git/bin/bash.exe")
    return str(windows) if os.name == "nt" and windows.exists() else command


class G16USBTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name)
        self.target = self.source / "target/linux/rockchip"
        self.dts = self.target / "files/arch/arm64/boot/dts/rockchip/rk3568-nsy-g16-plus.dts"
        usb.write(self.target / "Makefile", "KERNEL_PATCHVER:=6.6\n")
        self.original = '''/dts-v1/;
/ { compatible = "nsy,g16-plus", "rockchip,rk3568";
    vcc5v0_otg: vcc5v0-otg-regulator {
        gpio = <&gpio0 RK_PA5 GPIO_ACTIVE_HIGH>;
    };
};
&usb_host0_xhci { dr_mode = "host"; };
&pcie30phy { data-lanes = <1 2>; };
'''
        usb.write(self.dts, self.original)
        usb.write(self.target / "armv8/config-6.6", "CONFIG_USB_DWC3_HOST=y\nCONFIG_TEST_OTHER=y\n")
        usb.write(self.source / "package/kernel/linux/modules/usb.mk", '''define KernelPackage/usb-dwc3
  KCONFIG:= \\
    CONFIG_USB_DWC3_HOST=y \\
    CONFIG_USB_DWC3_GADGET=n \\
    CONFIG_USB_DWC3_DUAL_ROLE=n
endef
''')

    def test_prepare_preserves_other_hardware_and_overrides_package_kconfig(self):
        usb.prepare(self.source)
        self.assertEqual(self.original, self.dts.read_text().split('\n#include ')[0].rstrip() + '\n')
        config = (self.target / "armv8/config-6.6").read_text()
        self.assertIn("CONFIG_TEST_OTHER=y", config)
        self.assertNotIn("CONFIG_USB_DWC3_HOST=y", config)
        self.assertIn("CONFIG_USB_DWC3_DUAL_ROLE=y", config)
        self.assertIn("CONFIG_USB_CONFIGFS_F_FS=y", config)
        metadata = (self.source / "package/kernel/linux/modules/usb.mk").read_text()
        self.assertIn("CONFIG_USB_DWC3_DUAL_ROLE=y", metadata)
        self.assertTrue((self.source / "package/utils/g16-adbd/Makefile").is_file())
        self.assertTrue((self.source / "files/usr/bin/usb-mode").is_file())

    def test_prepare_is_idempotent(self):
        usb.prepare(self.source)
        before = {p.relative_to(self.source): p.read_bytes() for p in self.source.rglob('*') if p.is_file()}
        usb.prepare(self.source)
        after = {p.relative_to(self.source): p.read_bytes() for p in self.source.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_other_kernel_requires_review(self):
        usb.write(self.target / "Makefile", "KERNEL_PATCHVER:=6.12\n")
        with self.assertRaisesRegex(ValueError, "requires Linux 6.6"):
            usb.prepare(self.source)
        self.assertEqual(self.dts.read_text(), self.original)

    def test_verify_detects_lost_dual_role_and_missing_daemon(self):
        kernel = self.source / "build_dir/target-test/linux-rockchip_armv8/linux-6.6.99/.config"
        root = self.source / "build_dir/target-test/root-rockchip"
        usb.write(kernel, (usb.BOARD / "kernel.config").read_text())
        for filename in ("usr/sbin/adbd", "usr/bin/usb-mode", "etc/init.d/g16-usb-adb",
                         "etc/rc.d/S95g16-usb-adb"):
            usb.write(root / filename, "fixture\n")
        usb.verify(self.source)
        usb.write(kernel, kernel.read_text().replace("CONFIG_USB_DWC3_DUAL_ROLE=y", "# CONFIG_USB_DWC3_DUAL_ROLE is not set"))
        with self.assertRaisesRegex(ValueError, "USB_DWC3_DUAL_ROLE"):
            usb.verify(self.source)
        usb.write(kernel, (usb.BOARD / "kernel.config").read_text())
        (root / "usr/sbin/adbd").unlink()
        with self.assertRaisesRegex(ValueError, "usr/sbin/adbd"):
            usb.verify(self.source)

    @unittest.skipUnless(bash(), "Bash required for shell lifecycle tests")
    def test_lifecycle_and_failure_cleanup(self):
        result = subprocess.run([bash(), "tests/g16_usb_mode_lifecycle.sh"], cwd=REPO,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
