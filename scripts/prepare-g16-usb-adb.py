#!/usr/bin/env python3
"""Install the G16 USB dual-role overlay into the workflow's OpenWrt clone."""

import argparse
from pathlib import Path
import re
import shutil

REPO = Path(__file__).resolve().parent.parent
BOARD = REPO / "boards/g16-usb-adb"


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


def prepare(source):
    target = source / "target/linux/rockchip"
    if not re.search(r"^KERNEL_PATCHVER\s*:?=\s*6\.6\s*$",
                     (target / "Makefile").read_text(encoding="utf-8"), re.M):
        raise ValueError("G16 USB overlay requires Linux 6.6; review kernel changes first")
    dts = target / "files/arch/arm64/boot/dts/rockchip/rk3568-nsy-g16-plus.dts"
    text = dts.read_text(encoding="utf-8")
    for required in ('"nsy,g16-plus"', '&usb_host0_xhci {',
                     'gpio = <&gpio0 RK_PA5 GPIO_ACTIVE_HIGH>;',
                     'vcc5v0_otg: vcc5v0-otg-regulator {'):
        if required not in text:
            raise ValueError(f"Wrong G16 USB DTS: missing {required}")
    include = '#include "g16-usb-adb.dtsi"'
    if include not in text:
        write(dts, text.rstrip() + "\n\n" + include + "\n")
    write(dts.parent / "g16-usb-adb.dtsi", (BOARD / "g16-usb-adb.dtsi").read_text())

    config = target / "armv8/config-6.6"
    text = config.read_text(encoding="utf-8")
    for option in (BOARD / "kernel.config").read_text().splitlines():
        match = re.fullmatch(r"(CONFIG_\w+)=.*|# (CONFIG_\w+) is not set", option)
        if not match:
            continue
        symbol = match.group(1) or match.group(2)
        text = re.sub(rf"^(?:{symbol}=.*|# {symbol} is not set)\n?", "", text, flags=re.M)
        text = text.rstrip() + "\n" + option + "\n"
    write(config, text)

    # OpenWrt's kmod metadata otherwise forces HOST=y / DUAL_ROLE=n again.
    usb_mk = source / "package/kernel/linux/modules/usb.mk"
    text = usb_mk.read_text(encoding="utf-8")
    pattern = r"(^define KernelPackage/usb-dwc3\n)(.*?)(^endef$)"
    matches = list(re.finditer(pattern, text, re.M | re.S))
    if len(matches) != 1:
        raise ValueError("Cannot find unique usb-dwc3 package definition")
    match = matches[0]
    body = match.group(2)
    body, hosts = re.subn(r"CONFIG_USB_DWC3_HOST=[yn]", "CONFIG_USB_DWC3_HOST=n", body)
    body, duals = re.subn(r"CONFIG_USB_DWC3_DUAL_ROLE=[yn]", "CONFIG_USB_DWC3_DUAL_ROLE=y", body)
    if (hosts, duals) != (1, 1):
        raise ValueError("usb-dwc3 KCONFIG changed upstream; review dual-role overrides")
    write(usb_mk, text[:match.start(2)] + body + text[match.end(2):])

    patch = BOARD / "950-dwc3-g16-userspace-role.patch"
    write(target / "patches-6.6" / patch.name, patch.read_text())
    shutil.copytree(BOARD / "adbd", source / "package/utils/g16-adbd", dirs_exist_ok=True)
    shutil.copytree(BOARD / "files", source / "files", dirs_exist_ok=True)
    for path in (source / "files/usr/bin/usb-mode", source / "files/etc/init.d/g16-usb-adb"):
        path.chmod(0o755)
    print("Installed G16 DTS, DWC3 dual-role support, USB-only adbd and /usr/bin/usb-mode")


def verify(source):
    configs = list(source.glob("build_dir/target-*/linux-rockchip_armv8/linux-*/.config"))
    if len(configs) != 1:
        raise ValueError(f"Expected one built kernel config, found {len(configs)}")
    actual = set(configs[0].read_text().splitlines())
    expected = {line for line in (BOARD / "kernel.config").read_text().splitlines()
                if line.startswith("CONFIG_")}
    missing = expected - actual
    for line in (BOARD / "kernel.config").read_text().splitlines():
        match = re.fullmatch(r"# (CONFIG_\w+) is not set", line)
        if match and any(item.startswith(match.group(1) + "=") for item in actual):
            missing.add(line)
    if missing:
        raise ValueError(f"Built kernel lost required USB options: {sorted(missing)}")
    roots = list(source.glob("build_dir/target-*/root-rockchip"))
    if len(roots) != 1:
        raise ValueError(f"Expected one installed rootfs, found {len(roots)}")
    for filename in ("usr/sbin/adbd", "usr/bin/usb-mode", "etc/init.d/g16-usb-adb",
                     "etc/rc.d/S95g16-usb-adb"):
        if not (roots[0] / filename).exists():
            raise ValueError(f"Missing installed USB support: {filename}")
    print("Verified built kernel options, adbd, mode script and enabled boot service")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("openwrt", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        (verify if args.verify else prepare)(args.openwrt.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"G16 USB overlay: {error}\n")


if __name__ == "__main__":
    main()
