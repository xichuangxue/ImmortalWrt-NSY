#!/usr/bin/env python3
"""Build a 64 MiB G68 NOR image using the supplied vendor bootloader.

This is a raw programmer/MTD image, not a Rockchip update.img or a LuCI
sysupgrade implementation. No device is accessed or flashed by this script.
"""
import argparse
import gzip
import hashlib
import json
import lzma
import os
from pathlib import Path
import struct
import uuid
import zlib

BOARD = Path(__file__).resolve().parent.parent / "boards/g68-spinor"
FDT_MAGIC = 0xd00dfeed


def sha(data):
    return hashlib.sha256(data).hexdigest()


def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary


def cell(value):
    return struct.pack(">I", value)


def string(value):
    return value.encode() + b"\0"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse_fdt(blob):
    require(len(blob) >= 40, "Truncated FDT header")
    magic, total, off, strings_off, _, version, compat, _, string_size, struct_size = struct.unpack_from(">10I", blob)
    require(magic == FDT_MAGIC and version >= 17 and compat <= 17, "Invalid FDT header")
    require(40 <= total <= len(blob), "Invalid FDT total size")
    require(off + struct_size <= total and strings_off + string_size <= total, "FDT block outside image")
    names = blob[strings_off:strings_off + string_size]
    nodes, stack = {}, []
    end = off + struct_size
    while off + 4 <= end:
        tag = struct.unpack_from(">I", blob, off)[0]
        off += 4
        if tag == 1:
            stop = blob.index(b"\0", off, end)
            name = blob[off:stop].decode()
            path = (stack[-1].rstrip("/") if stack else "") + "/" + name
            require(path not in nodes, "Duplicate FDT node")
            nodes[path] = {}
            stack.append(path)
            off = align(stop + 1, 4)
        elif tag == 2:
            require(bool(stack), "Unbalanced FDT")
            stack.pop()
        elif tag == 3:
            length, name_off = struct.unpack_from(">II", blob, off)
            off += 8
            require(bool(stack) and off + length <= end and name_off < len(names), "Invalid FDT property")
            key = names[name_off:names.index(b"\0", name_off)].decode()
            require(key not in nodes[stack[-1]], "Duplicate FDT property")
            nodes[stack[-1]][key] = blob[off:off + length]
            off = align(off + length, 4)
        elif tag == 4:
            continue
        elif tag == 9:
            require(not stack, "Unclosed FDT node")
            return nodes
        else:
            raise ValueError(f"Invalid FDT tag {tag}")
    raise ValueError("FDT has no end token")


def encode_fdt(nodes):
    structure, names = bytearray(), bytearray()
    indexes = {}
    def pad(b):
        return b + b"\0" * (-len(b) % 4)
    def emit(path):
        name = "" if path == "/" else path.rsplit("/", 1)[1]
        structure.extend(cell(1) + pad(string(name)))
        for key, value in nodes[path].items():
            if key not in indexes:
                indexes[key] = len(names)
                names.extend(string(key))
            structure.extend(struct.pack(">III", 3, len(value), indexes[key]) + pad(value))
        for child in nodes:
            if child != "/" and (child.rsplit("/", 1)[0] or "/") == path:
                emit(child)
        structure.extend(cell(2))
    emit("/")
    structure.extend(cell(9))
    start = 56  # header plus the empty reservation terminator
    blob = struct.pack(">10I", FDT_MAGIC, start + len(structure) + len(names), start,
                       start + len(structure), 40, 17, 16, 0, len(names), len(structure))
    blob += b"\0" * 16 + structure + names
    require(parse_fdt(blob) == nodes, "FDT serialization mismatch")
    return blob


def load_layout():
    layout = json.loads((BOARD / "layout.json").read_text(encoding="utf-8"))
    cursor = 0
    for p in layout["partitions"]:
        require(p["offset"] == cursor and p["size"] > 0, "NOR partitions must cover flash without overlaps/gaps")
        require(p["offset"] % layout["erase_size"] == 0 and p["size"] % layout["erase_size"] == 0,
                "NOR partitions must be eraseblock aligned")
        cursor += p["size"]
    require(cursor == layout["flash_size"] == 64 * 1024 * 1024, "Expected exactly 64 MiB NOR")
    return layout


def validate_dtb(dtb, layout):
    nodes = parse_fdt(dtb)
    require(b"nsy,g68-plus\0" in nodes["/"]["compatible"], "Wrong board DTB")
    matches = [p for p, props in nodes.items() if props.get("compatible") == string("fixed-partitions")
               and "/spi@fe300000/" in p]
    require(len(matches) == 1, "Expected one SFC fixed-partitions node")
    prefix = matches[0] + "/"
    found = []
    for path, props in nodes.items():
        if path.startswith(prefix) and "/" not in path[len(prefix):]:
            found.append((props["label"].rstrip(b"\0").decode(), *struct.unpack(">II", props["reg"])))
    expected = [(p["name"], p["offset"], p["size"]) for p in layout["partitions"]]
    require(sorted(found, key=lambda p: p[1]) == expected, "DTB partitions do not match layout.json")
    bootargs = nodes["/chosen"]["bootargs"].decode()
    require("root=/dev/mtdblock3" in bootargs and "rootfstype=squashfs" in bootargs, "Wrong NOR root bootargs")


def fit_payload(fit, props):
    size = struct.unpack(">I", props["data-size"])[0]
    pos = struct.unpack(">I", props["data-position"])[0]
    require(pos + size <= len(fit), "FIT payload exceeds file")
    return fit[pos:pos + size]


def verify_fit(fit):
    nodes = parse_fdt(fit)
    for path, props in nodes.items():
        if path.startswith("/images/") and path.count("/") == 2:
            payload = fit_payload(fit, props)
            require(nodes[path + "/hash"]["algo"] == string("sha256"), "Expected FIT SHA256")
            require(hashlib.sha256(payload).digest() == nodes[path + "/hash"]["value"], "FIT payload hash mismatch")
    return nodes


def make_fit(kernel, dtb, epoch):
    require(len(kernel) >= 64 and kernel[56:60] == b"ARM\x64", "Expected a raw ARM64 Linux Image")
    text_offset = struct.unpack_from("<Q", kernel, 8)[0]
    require(text_offset < 2 * 1024 * 1024, "Unexpected ARM64 text offset")
    # This vendor U-Boot records kernel_addr_r (0x00280000) before the
    # decompressor runs, then relocates from that address at OS handoff.
    # Loading directly at 0x02000000 leaves the recorded source stale and
    # causes the final memmove to overwrite the valid kernel. Match the
    # factory FIT's effective load/entry; U-Boot handles Image alignment.
    load = 0x00280000
    memory_size = max(len(kernel), struct.unpack_from("<Q", kernel, 16)[0])
    require(load + memory_size < 0x08000000, "Kernel would overlap vendor secure-memory/FDT area")
    compressed = lzma.compress(kernel, format=lzma.FORMAT_ALONE, filters=[{
        "id": lzma.FILTER_LZMA1, "dict_size": 8 * 1024 * 1024, "lc": 3, "lp": 0, "pb": 2}])
    # Match the vendor stream: properties byte 0x5d and unknown-size/EOS
    # encoding. Rewriting that length while retaining EOS corrupts the stream.
    require(lzma.decompress(compressed, format=lzma.FORMAT_ALONE) == kernel, "LZMA round-trip mismatch")
    nodes = {"/": {"description": string("NSY G68 SPI NOR OpenWrt"), "#address-cells": cell(1),
                    "version": cell(0), "totalsize": cell(0), "timestamp": cell(epoch)}, "/images": {}}
    pos = 0x800
    blobs = []
    for name, payload, props in [
        ("fdt", dtb, {"type": string("flat_dt"), "arch": string("arm64"),
                      "compression": string("none"), "load": cell(0x08300000)}),
        ("kernel", compressed, {"type": string("kernel"), "arch": string("arm64"), "os": string("linux"),
                                "compression": string("lzma"), "load": cell(load), "entry": cell(load)}),
    ]:
        nodes["/images/" + name] = dict(props, **{"data-size": cell(len(payload)), "data-position": cell(pos)})
        nodes["/images/" + name + "/hash"] = {"algo": string("sha256"), "value": hashlib.sha256(payload).digest()}
        blobs.append((pos, payload))
        pos = align(pos + len(payload), 512)
    nodes["/configurations"] = {"default": string("conf")}
    nodes["/configurations/conf"] = {"description": string("NSY G68 NOR"), "rollback-index": cell(0),
                                     "kernel": string("kernel"), "fdt": string("fdt")}
    # Rockchip's vendor FIT loader uses the root totalsize property, not only
    # the FDT header totalsize, to read external component data from flash.
    nodes["/"]["totalsize"] = cell(pos)
    header = encode_fdt(nodes)
    require(len(header) <= 0x800, "FIT metadata exceeds its reserved prefix")
    fit = bytearray(pos)
    fit[:len(header)] = header
    for off, payload in blobs:
        fit[off:off + len(payload)] = payload
    checked = verify_fit(fit)
    require(fit_payload(fit, checked["/images/fdt"]) == dtb, "FIT DTB mismatch")
    return bytes(fit)


def write_gpt(image, layout):
    sector_count = len(image) // 512
    entries = bytearray(128 * 128)
    partition_type = uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4").bytes_le
    index = 0
    for p in layout["partitions"]:
        if p["name"] in ("loader", "gpt-backup"):
            continue
        off = index * 128
        entries[off:off + 16] = partition_type
        entries[off + 16:off + 32] = uuid.uuid5(uuid.NAMESPACE_URL, "nsy-g68-spinor/" + p["name"]).bytes_le
        struct.pack_into("<QQQ", entries, off + 32, p["offset"] // 512, (p["offset"] + p["size"]) // 512 - 1, 0)
        name = p["name"].encode("utf-16le")
        entries[off + 56:off + 56 + len(name)] = name
        index += 1
    disk_guid = uuid.uuid5(uuid.NAMESPACE_URL, "nsy-g68-spinor/64MiB").bytes_le
    def header(current, backup, table):
        data = bytearray(512)
        struct.pack_into("<8sIIIIQQQQ16sQIII", data, 0, b"EFI PART", 0x10000, 92, 0, 0,
                         current, backup, 34, sector_count - 34, disk_guid, table, 128, 128, zlib.crc32(entries))
        struct.pack_into("<I", data, 16, zlib.crc32(data[:92]))
        return data
    # Only the protective MBR/GPT area of the preserved loader is replaced.
    mbr = bytearray(512)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\0\x02\0", 0xee, b"\xff" * 3, 1, sector_count - 1)
    mbr[510:] = b"\x55\xaa"
    image[:512] = mbr
    image[512:1024] = header(1, sector_count - 1, 2)
    image[1024:1024 + len(entries)] = entries
    image[-512 - len(entries):-512] = entries
    image[-512:] = header(sector_count - 1, 1, sector_count - 33)
    verify_gpt(image)


def verify_gpt(image):
    tables = []
    sectors = len(image) // 512
    for lba in (1, sectors - 1):
        block = bytearray(image[lba * 512:(lba + 1) * 512])
        require(block[:8] == b"EFI PART", "Missing GPT header")
        size, expected = struct.unpack_from("<II", block, 12)
        struct.pack_into("<I", block, 16, 0)
        require(zlib.crc32(block[:size]) == expected, "Bad GPT header CRC")
        current, backup, first, last = struct.unpack_from("<4Q", block, 24)
        require(current == lba and backup == (sectors - 1 if lba == 1 else 1), "Bad GPT header LBAs")
        require(first == 34 and last == sectors - 34, "Bad GPT usable range")
        start, count, length, crc = struct.unpack_from("<QIII", block, 72)
        table = image[start * 512:start * 512 + count * length]
        require(zlib.crc32(table) == crc, "Bad GPT entry CRC")
        previous = first - 1
        for off in range(0, len(table), length):
            if not any(table[off:off + 16]):
                continue
            lo, hi = struct.unpack_from("<QQ", table, off + 32)
            require(previous < lo <= hi <= last, "GPT partition overlaps or exceeds flash")
            previous = hi
        tables.append(table)
    require(tables[0] == tables[1], "Primary and backup GPT differ")


def build(kernel, dtb, rootfs, bootloader, factory, epoch):
    layout = load_layout()
    parts = {p["name"]: p for p in layout["partitions"]}
    require(len(bootloader) == parts["boot"]["offset"], "Vendor bootloader prefix must be exactly 3 MiB")
    require(len(factory) == parts["Factory"]["size"], "Factory must be exactly 64 KiB")
    verify_fit(bootloader[0x100000:])
    validate_dtb(dtb, layout)
    require(len(rootfs) >= 96 and rootfs[:4] == b"hsqs", "Expected a squashfs root filesystem")
    require(struct.unpack_from("<H", rootfs, 28)[0] == 4, "Expected squashfs version 4")
    used = struct.unpack_from("<Q", rootfs, 40)[0]
    require(96 <= used <= len(rootfs), "Invalid squashfs bytes_used")
    overlay = align(used, layout["erase_size"])
    require(len(rootfs) <= overlay, "Unexpected data beyond the first squashfs-aligned eraseblock")
    require(overlay + layout["minimum_overlay_size"] <= parts["rootfs"]["size"],
            "rootfs exceeds 43 MiB usable space; reserve at least 4 MiB for JFFS2 overlay and trim packages")
    fit = make_fit(kernel, dtb, epoch)
    require(len(fit) <= parts["boot"]["size"], "Compressed kernel + DTB exceeds the 13 MiB boot partition")
    image = bytearray(b"\xff") * layout["flash_size"]
    for off, payload in [(0, bootloader), (parts["boot"]["offset"], fit),
                         (parts["rootfs"]["offset"], rootfs), (parts["Factory"]["offset"], factory)]:
        image[off:off + len(payload)] = payload
    # Standard OpenWrt first-boot overlay marker, outside the squashfs payload.
    marker = parts["rootfs"]["offset"] + overlay
    image[marker:marker + 4] = bytes.fromhex("deadc0de")
    write_gpt(image, layout)
    require(image[34 * 512:len(bootloader)] == bootloader[34 * 512:], "Vendor boot code was modified")
    require(image[parts["boot"]["offset"]:parts["boot"]["offset"] + len(fit)] == fit, "FIT write mismatch")
    require(image[parts["rootfs"]["offset"]:parts["rootfs"]["offset"] + len(rootfs)] == rootfs, "Rootfs write mismatch")
    require(image[parts["Factory"]["offset"]:parts["Factory"]["offset"] + len(factory)] == factory, "Factory write mismatch")
    return bytes(image), fit, {"layout": layout, "overlay_offset": marker,
                               "overlay_available": parts["rootfs"]["size"] - overlay,
                               "fit_size": len(fit), "kernel_sha256": sha(kernel), "dtb_sha256": sha(dtb),
                               "rootfs_sha256": sha(rootfs), "bootloader_prefix_sha256": sha(bootloader),
                               "factory_sha256": sha(factory), "image_sha256": sha(image)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--dtb", type=Path, required=True)
    parser.add_argument("--rootfs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-commit", default="unknown")
    args = parser.parse_args()
    try:
        provenance = json.loads((BOARD / "source.json").read_text(encoding="utf-8"))
        bootloader = gzip.decompress((BOARD / "vendor-bootloader.bin.gz").read_bytes())
        factory = (BOARD / "factory.bin").read_bytes()
        require(sha(bootloader) == provenance["bootloader_prefix"]["sha256"], "Vendor bootloader checksum mismatch")
        require(sha(factory) == provenance["factory"]["sha256"], "Factory checksum mismatch")
        image, fit, report = build(args.kernel.read_bytes(), args.dtb.read_bytes(), args.rootfs.read_bytes(),
                                   bootloader, factory, int(os.environ.get("SOURCE_DATE_EPOCH", "0")))
        require(not args.output.exists(), "Refusing to overwrite an existing image")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(image)
        require(sha(args.output.read_bytes()) == report["image_sha256"], "Image readback failed")
        args.output.with_suffix(".boot.itb").write_bytes(fit)
        compressed = gzip.compress(image, compresslevel=6, mtime=0)
        args.output.with_suffix(args.output.suffix + ".gz").write_bytes(compressed)
        require(gzip.decompress(compressed) == image, "Gzip round-trip mismatch")
        report.update({"format": "64 MiB raw SPI NOR image; offline/programmer flashing",
                       "source_commit": args.source_commit, "image": args.output.name,
                       "gzip_sha256": sha(compressed), "vendor_source": provenance,
                       "verified": ["Both GPT header and table CRCs", "Preserved boot code after GPT area",
                                    "FIT external payload SHA256", "LZMA round trip", "DTB partition layout",
                                    "Rootfs and Factory byte comparison", "Output readback and gzip round trip"],
                       "hardware_tested": False})
        args.output.with_suffix(".manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Built {args.output.name}: {len(image)} bytes, boot FIT {len(fit)} bytes, overlay {report['overlay_available']} bytes")
    except (ValueError, KeyError, struct.error, lzma.LZMAError) as exc:
        parser.exit(1, f"NOR image error: {exc}\n")


if __name__ == "__main__":
    main()
