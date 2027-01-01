#!/usr/bin/env python3
"""Install and verify G16 USB Ethernet hotplug support in the CI OpenWrt tree."""

import argparse
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BOARD = REPO / "boards/g16-usb-lan"
PACKAGES = ("kmod-usb-net", "kmod-usb-net-rtl8152", "kmod-usb-net-asix-ax88179",
            "kmod-usb-net-cdc-ether", "flock")
FILES = ("usr/bin/usb-lan", "etc/init.d/usb-lan", "etc/hotplug.d/net/95-usb-lan",
         "etc/hotplug.d/iface/95-usb-lan")
DRIVERS = {"CONFIG_USB_RTL8152": "r8152", "CONFIG_USB_NET_AX88179_178A": "ax88179_178a",
           "CONFIG_USB_USBNET": "usbnet", "CONFIG_USB_NET_CDCETHER": "cdc_ether"}


def prepare(source):
    if not (source / "target/linux/rockchip/Makefile").is_file():
        raise ValueError("Expected a Rockchip OpenWrt checkout")
    for filename in FILES:
        path = source / "files" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        # Normalize line endings, including when prepared on Windows.
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write((BOARD / "files" / filename).read_text(encoding="utf-8"))
        path.chmod(0o755)
    print("Installed USB Ethernet hotplug/boot hooks and /usr/bin/usb-lan")


def verify_config(source):
    config = set((source / ".config").read_text(encoding="utf-8").splitlines())
    missing = [name for name in PACKAGES if f"CONFIG_PACKAGE_{name}=y" not in config]
    if missing:
        raise ValueError(f"Packages must be included in the firmware (=y): {missing}")
    print("Verified RTL8152, AX88179, CDC Ethernet and USB networking packages are selected")


def verify(source):
    verify_config(source)
    configs = list(source.glob("build_dir/target-*/linux-rockchip_armv8/linux-*/.config"))
    roots = list(source.glob("build_dir/target-*/root-rockchip"))
    if len(configs) != 1 or len(roots) != 1:
        raise ValueError("Expected exactly one built kernel config and one root-rockchip directory")
    config = set(configs[0].read_text(encoding="utf-8").splitlines())
    root = roots[0]
    for symbol, module in DRIVERS.items():
        if not ({f"{symbol}=m", f"{symbol}=y"} & config):
            raise ValueError(f"Required USB Ethernet driver is disabled: {symbol}")
        if f"{symbol}=m" in config:
            if len(list(root.glob(f"lib/modules/*/{module}.ko"))) != 1:
                raise ValueError(f"Driver module was not installed: {module}.ko")
            autoload = list((root / "etc/modules.d").glob("*"))
            if not any(module in path.read_text(encoding="utf-8").splitlines() for path in autoload if path.is_file()):
                raise ValueError(f"Driver autoload rule was not installed: {module}")
    for filename in FILES + ("etc/rc.d/S99usb-lan",):
        if not (root / filename).exists():
            raise ValueError(f"Missing USB Ethernet hotplug support: {filename}")
    print("Verified USB Ethernet kernel drivers, installed modules, autoload and LAN bridge hooks")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("openwrt", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-config", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    action = verify if args.verify else verify_config if args.verify_config else prepare
    try:
        action(args.openwrt.resolve())
    except (OSError, ValueError) as error:
        parser.exit(1, f"G16 USB LAN: {error}\n")


if __name__ == "__main__":
    main()
