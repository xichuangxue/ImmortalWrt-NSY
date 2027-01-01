"""Offline NOR format/partition checks; synthetic kernel/rootfs are not bootable."""
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("nor", ROOT / "scripts/pack-g68-spinor.py")
nor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nor)


class NorImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.layout = nor.load_layout()
        cls.prefix = gzip.decompress((nor.BOARD / "vendor-bootloader.bin.gz").read_bytes())
        cls.factory = (nor.BOARD / "factory.bin").read_bytes()
        cls.kernel = bytearray(1024 * 1024)
        cls.kernel[56:60] = b"ARM\x64"
        struct.pack_into("<Q", cls.kernel, 8, 0x80000)
        cls.kernel = bytes(cls.kernel)
        cls.nodes = {
            "/": {"compatible": b"nsy,g68-plus\0rockchip,rk3568\0"},
            "/chosen": {"bootargs": b"console=ttyS2,1500000 root=/dev/mtdblock3 rootfstype=squashfs ro\0"},
            "/spi@fe300000": {}, "/spi@fe300000/flash@0": {},
            "/spi@fe300000/flash@0/partitions": {"compatible": b"fixed-partitions\0"},
        }
        for p in cls.layout["partitions"]:
            cls.nodes[f'/spi@fe300000/flash@0/partitions/partition@{p["offset"]:x}'] = {
                "label": p["name"].encode() + b"\0", "reg": struct.pack(">II", p["offset"], p["size"])}
        cls.dtb = nor.encode_fdt(cls.nodes)
        fs = bytearray(4096)
        fs[:4] = b"hsqs"
        struct.pack_into("<H", fs, 28, 4)
        struct.pack_into("<Q", fs, 40, 4096)
        cls.rootfs = bytes(fs)

    def test_real_vendor_fit_and_provenance(self):
        meta = json.loads((nor.BOARD / "source.json").read_text())
        self.assertEqual(hashlib.sha256(self.prefix).hexdigest(), meta["bootloader_prefix"]["sha256"])
        self.assertEqual(hashlib.sha256(self.factory).hexdigest(), meta["factory"]["sha256"])
        nodes = nor.verify_fit(self.prefix[0x100000:])
        self.assertEqual(nodes["/configurations"]["default"], b"conf\0")
        damaged = bytearray(self.prefix[0x100000:])
        damaged[0x1000] ^= 1
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            nor.verify_fit(damaged)

    def test_complete_flash_and_independent_gpt_crc(self):
        image, fit, report = nor.build(self.kernel, self.dtb, self.rootfs, self.prefix, self.factory, 1700000000)
        self.assertEqual(len(image), 64 * 1024 * 1024)
        self.assertEqual(image[34 * 512:0x300000], self.prefix[34 * 512:])
        self.assertEqual(image[0x300000:0x300000 + len(fit)], fit)
        self.assertEqual(image[0x1000000:0x1001000], self.rootfs)
        self.assertEqual(image[0x3f00000:0x3f10000], self.factory)
        self.assertEqual(image[report["overlay_offset"]:report["overlay_offset"] + 4], bytes.fromhex("deadc0de"))
        self.assertGreaterEqual(report["overlay_available"], 4 * 1024 * 1024)
        # Decode headers independently of the packer's GPT verification helper.
        tables = []
        for pos in (512, len(image) - 512):
            header = bytearray(image[pos:pos + 92])
            stored_crc = int.from_bytes(header[16:20], "little")
            header[16:20] = b"\0" * 4
            self.assertEqual(zlib.crc32(header), stored_crc)
            table_lba = int.from_bytes(header[72:80], "little")
            table = image[table_lba * 512:table_lba * 512 + 16384]
            self.assertEqual(zlib.crc32(table), int.from_bytes(header[88:92], "little"))
            tables.append(table)
        self.assertEqual(tables[0], tables[1])
        entries = []
        for pos in range(0, len(tables[0]), 128):
            e = tables[0][pos:pos + 128]
            if any(e[:16]):
                lo, hi = struct.unpack_from("<QQ", e, 32)
                entries.append((e[56:128].decode("utf-16le").rstrip("\0"), lo * 512, (hi - lo + 1) * 512))
        self.assertEqual(entries[:3], [("uboot", 0x100000, 0x200000), ("boot", 0x300000, 0xd00000),
                                      ("rootfs", 0x1000000, 0x2f00000)])
        damaged = bytearray(image)
        damaged[-512 + 16] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            nor.verify_gpt(damaged)

    def test_fit_addresses_payloads_and_size(self):
        fit = nor.make_fit(self.kernel, self.dtb, 1700000000)
        nodes = nor.verify_fit(fit)
        self.assertEqual(int.from_bytes(nodes["/"]["totalsize"], "big"), len(fit))
        self.assertEqual(nodes["/images/kernel"]["load"], struct.pack(">I", 0x00280000))
        self.assertEqual(nodes["/images/kernel"]["entry"], struct.pack(">I", 0x00280000))
        self.assertEqual(nodes["/images/fdt"]["load"], struct.pack(">I", 0x08300000))
        self.assertEqual(nor.fit_payload(fit, nodes["/images/fdt"]), self.dtb)
        import lzma
        self.assertEqual(lzma.decompress(nor.fit_payload(fit, nodes["/images/kernel"])), self.kernel)
        self.assertEqual(fit, nor.make_fit(self.kernel, self.dtb, 1700000000))

    def test_zero_text_offset_keeps_vendor_decompression_source(self):
        # Linux 6.6 uses TEXT_OFFSET=0. Its FIT still needs the vendor's
        # decompression address, before U-Boot aligns the final entry to 2MiB.
        kernel = bytearray(self.kernel)
        struct.pack_into('<Q', kernel, 8, 0)
        fit = nor.make_fit(bytes(kernel), self.dtb, 1700000000)
        nodes = nor.verify_fit(fit)
        self.assertEqual(nodes['/images/kernel']['load'], struct.pack('>I', 0x00280000))
        self.assertEqual(nodes['/images/kernel']['entry'], struct.pack('>I', 0x00280000))
        import lzma
        self.assertEqual(lzma.decompress(nor.fit_payload(fit, nodes['/images/kernel'])), bytes(kernel))

    def test_reject_wrong_partition_and_root_device(self):
        nodes = {p: props.copy() for p, props in self.nodes.items()}
        nodes["/spi@fe300000/flash@0/partitions/partition@1000000"]["reg"] = struct.pack(">II", 0x1100000, 0x2e00000)
        with self.assertRaisesRegex(ValueError, "partitions"):
            nor.validate_dtb(nor.encode_fdt(nodes), self.layout)
        nodes = {p: props.copy() for p, props in self.nodes.items()}
        nodes["/chosen"]["bootargs"] = b"root=/dev/mtdblock6 rootfstype=squashfs\0"
        with self.assertRaisesRegex(ValueError, "bootargs"):
            nor.validate_dtb(nor.encode_fdt(nodes), self.layout)

    def test_reject_rootfs_without_overlay_space(self):
        rootfs = bytearray(44 * 1024 * 1024)
        rootfs[:len(self.rootfs)] = self.rootfs
        struct.pack_into("<Q", rootfs, 40, len(rootfs))
        with self.assertRaisesRegex(ValueError, "reserve at least 4 MiB"):
            nor.build(self.kernel, self.dtb, rootfs, self.prefix, self.factory, 0)

    def test_reject_bad_formats(self):
        with self.assertRaisesRegex(ValueError, "ARM64"):
            nor.make_fit(b"not an ARM64 Image", self.dtb, 0)
        with self.assertRaisesRegex(ValueError, "squashfs"):
            nor.build(self.kernel, self.dtb, b"not squashfs", self.prefix, self.factory, 0)
        with self.assertRaisesRegex(ValueError, "3 MiB"):
            nor.build(self.kernel, self.dtb, self.rootfs, self.prefix[:-1], self.factory, 0)

    def test_cli_outputs_and_gzip_readback(self):
        with tempfile.TemporaryDirectory(prefix="g68-nor-test-") as directory:
            root = Path(directory)
            for name, value in (("Image", self.kernel), ("board.dtb", self.dtb), ("rootfs.squashfs", self.rootfs)):
                (root / name).write_bytes(value)
            image = root / "synthetic-test.img"
            subprocess.run([sys.executable, str(ROOT / "scripts/pack-g68-spinor.py"),
                            "--kernel", str(root / "Image"), "--dtb", str(root / "board.dtb"),
                            "--rootfs", str(root / "rootfs.squashfs"), "--output", str(image)],
                           check=True, capture_output=True, text=True)
            report = json.loads(image.with_suffix(".manifest.json").read_text())
            self.assertEqual(image.stat().st_size, 67108864)
            self.assertEqual(hashlib.sha256(image.read_bytes()).hexdigest(), report["image_sha256"])
            with gzip.open(image.with_suffix(".img.gz"), "rb") as f:
                digest = hashlib.sha256()
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    digest.update(chunk)
                self.assertEqual(digest.hexdigest(), report["image_sha256"])
            nor.verify_fit(image.with_suffix(".boot.itb").read_bytes())


if __name__ == "__main__":
    unittest.main()
