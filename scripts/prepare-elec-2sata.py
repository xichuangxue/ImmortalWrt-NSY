#!/usr/bin/env python3
"""Build OpenWrt with the vendor-derived dual-SATA DTS adapted to Linux 6.1 bindings."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def append_block(path, name, text):
    start, end = f"# BEGIN {name}\n", f"# END {name}\n"
    current = path.read_text(encoding="utf-8")
    if start in current:
        before, tail = current.split(start, 1)
        _, after = tail.split(end, 1)
        current = before + after
    write(path, current.rstrip() + "\n\n" + start + text.rstrip() + "\n" + end)


def replace_once(path, old, new, marker):
    text = path.read_text(encoding="utf-8")
    if marker in text:
        return
    if text.count(old) != 1:
        raise SystemExit(f"Review the vendor-DTS compatibility change in {path}")
    write(path, text.replace(old, new))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("openwrt", type=Path)
    parser.add_argument("--network-mode", choices=("lan", "router"), default="lan")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parent.parent
    source = args.openwrt.resolve()
    board = repo / "boards/elec-2sata"
    image = source / "target/linux/rockchip/image"
    uboot = source / "package/boot/uboot-rockchip"
    if not (image / "armv8.mk").is_file():
        parser.error(f"Not a rockchip OpenWrt source checkout: {source}")
    uboot_mk = (uboot / "Makefile").read_text(encoding="utf-8")
    if "PKG_VERSION:=2024.10" not in uboot_mk:
        raise SystemExit("Review the board support against the new U-Boot version first")

    dts_path = repo / "dts/rk3568-elec-2sata.dts"
    manifest = json.loads((board / "source.json").read_text(encoding="utf-8"))
    reference = board / manifest["hardware_reference"]["dts"]
    if hashlib.sha256(reference.read_bytes()).hexdigest() != manifest["hardware_reference"]["dts_sha256"]:
        raise SystemExit("Factory reference DTS checksum mismatch")
    digest = hashlib.sha256(dts_path.read_bytes()).hexdigest()
    if digest != manifest["linux_dts"]["sha256"]:
        raise SystemExit("Adapted Linux DTS checksum mismatch; update source.json after reviewing changes")
    dts_dest = source / "target/linux/rockchip/files/arch/arm64/boot/dts/rockchip/rk3568-elec-2sata.dts"
    dts_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(dts_path, dts_dest)
    # U-Boot needs its own control DT bindings; never install this as Linux's DTS.
    write(uboot / "src/dts/upstream/src/arm64/rockchip/rk3568-elec-2sata.dts",
          (board / "rk3568-elec-2sata-uboot.dts").read_text(encoding="utf-8"))
    for src, dest in (
        ("rk3568-elec-2sata-u-boot.dtsi", "src/arch/arm/dts/rk3568-elec-2sata-u-boot.dtsi"),
        ("elec-2sata-rk3568_defconfig", "src/configs/elec-2sata-rk3568_defconfig"),
    ):
        write(uboot / dest, (board / src).read_text(encoding="utf-8"))

    # Insert before BuildPackage so the new variant is included during metadata generation.
    marker = "# BEGIN ELEC-2SATA UBOOT\n"
    finish = "# END ELEC-2SATA UBOOT\n"
    if marker in uboot_mk:
        before, tail = uboot_mk.split(marker, 1)
        _, after = tail.split(finish, 1)
        uboot_mk = before.rstrip() + "\n\n" + after.lstrip("\n")
    if "define Build/Prepare\n" in uboot_mk:
        raise SystemExit("U-Boot already overrides Build/Prepare; merge the DT registration hook")
    anchor = "$(eval $(call BuildPackage/U-Boot))"
    if uboot_mk.count(anchor) != 1:
        raise SystemExit("Cannot locate the U-Boot package registration")
    block = marker + (board / "uboot.mk").read_text(encoding="utf-8") + finish + "\n"
    write(uboot / "Makefile", uboot_mk.replace(anchor, block + anchor))
    append_block(image / "armv8.mk", "ELEC-2SATA IMAGE", (board / "image.mk").read_text(encoding="utf-8"))
    write(image / "elec-2sata.bootscript", (board / "elec-2sata.bootscript").read_text(encoding="utf-8"))

    # Retain the factory MDIO property while adapting its driver-side binding.
    smi_driver = source / "target/linux/generic/files/drivers/net/phy/rtl8366_smi.c"
    replace_once(smi_driver,
                 '\tmdio_node = of_parse_phandle(np, "mii-bus", 0);\n',
                 '\tmdio_node = of_parse_phandle(np, "mii-bus", 0);\n'
                 '\t/* ELEC vendor DTS uses realtek,mdio. */\n'
                 '\tif (!mdio_node)\n'
                 '\t\tmdio_node = of_parse_phandle(np, "realtek,mdio", 0);\n',
                 '/* ELEC vendor DTS uses realtek,mdio. */')

    # The factory driver supplied its CPU-link defaults in C, not in the DTS.
    driver = source / "target/linux/generic/files/drivers/net/phy/rtl8367b.c"
    old = "\tsmi->cpu_port = UINT_MAX;\n"
    new = old + (
        '\t/* ELEC-2SATA vendor DTS: initial CPU-link default, verify on hardware. */\n'
        '\tif (of_machine_is_compatible("rockchip,rk3568-evb1-ddr4-v10-linux-spi-nor") &&\n'
        '\t    of_device_is_compatible(pdev->dev.of_node, "realtek,rtl8367s"))\n'
        '\t\tsmi->cpu_port = 7;\n'
        '\tof_property_read_u32(pdev->dev.of_node, "cpu_port", &smi->cpu_port);\n'
        '\tif (smi->cpu_port != UINT_MAX && smi->cpu_port >= smi->num_ports) {\n'
        '\t\terr = -EINVAL;\n\t\tgoto err_free_smi;\n\t}\n'
    )
    replace_once(driver, old, new, '/* ELEC-2SATA vendor DTS:')
    old = '\tprop = of_get_property(smi->parent->of_node, name, &size);\n'
    new = (
        '\t/* ELEC vendor DTS omits extif properties used by the swconfig driver. */\n'
        '\tstatic const __be32 elec_extif2[] = {\n'
        '\t\tcpu_to_be32(1), cpu_to_be32(0), cpu_to_be32(1),\n'
        '\t\tcpu_to_be32(1), cpu_to_be32(1), cpu_to_be32(1),\n'
        '\t\tcpu_to_be32(1), cpu_to_be32(1), cpu_to_be32(2),\n'
        '\t};\n\n' + old +
        '\tif (!prop && id == 2 &&\n'
        '\t    of_machine_is_compatible("rockchip,rk3568-evb1-ddr4-v10-linux-spi-nor") &&\n'
        '\t    of_device_is_compatible(smi->parent->of_node, "realtek,rtl8367s")) {\n'
        '\t\tprop = elec_extif2;\n'
        '\t\tsize = sizeof(elec_extif2);\n'
        '\t\tdev_info(smi->parent, "vendor DT: using initial CPU port7/extif2 RGMII defaults\\n");\n'
        '\t}\n'
    )
    replace_once(driver, old, new, '/* ELEC vendor DTS omits extif')

    network = source / "files/etc/board.d/03_elec-2sata-network"
    text = (board / "03_elec-2sata-network").read_text(encoding="utf-8")
    write(network, text.replace("@NETWORK_MODE@", args.network_mode))
    network.chmod(0o755)
    write(source / "files/etc/config/fstab", (board / "fstab").read_text(encoding="utf-8"))
    shutil.copyfile(board / "source.json", source / "files/etc/elec-2sata-source.json")
    print(f"Registered elec_2sata: Linux 6.1 binding DTS SHA256={digest}, network={args.network_mode}")


if __name__ == "__main__":
    main()
