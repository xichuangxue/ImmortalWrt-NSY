# G68 W25Q512 SPI NOR workflow

在 Actions 选择 `nsy-g68-plus-spinor`，点击 **Run workflow**。目标是已更换
W25Q512 的 64MiB SPI NOR；runner 为 Ubuntu 22.04，发布使用自带的 GITHUB_TOKEN。

## 上传到 GitHub 的文件

```text
.github/workflows/nsy-g68-plus-spinor.yml
configs/g68-plus-spinor.config
dts/rk3568-nsy-g68-plus-spiNor.dts
scripts/prepare-g68-spinor.py
scripts/pack-g68-spinor.py
tests/test_g68_spinor.py
boards/g68-spinor/image.mk
boards/g68-spinor/kernel.config
boards/g68-spinor/layout.json
boards/g68-spinor/source.json
boards/g68-spinor/vendor-bootloader.bin.gz
boards/g68-spinor/factory.bin
boards/g68-spinor/README.md
```

还需保留原项目的 diy-mini.sh、scripts/init-settings.sh、scripts/preset-clash-core.sh、
configfiles/ 和 patches/bd-one/010-binutils-host-zstd.patch。
不需要将整个 32MiB 原厂备份上传；提取出的启动前缀压缩后约 1.1MB。

## 新增完整镜像

编译后新增以下文件，并同时上传至 Artifact 和 Release：

- `immortalwrt-rockchip-armv8-nsy_g68-plus-squashfs-sysupgrade.img`
- 同名 `.img.gz`
- 同名前缀的 `.boot.itb`：压缩内核和新 DTB 组成的启动 FIT。
- 同名前缀的 `.manifest.json`：分区布局、来源、组件 SHA256、离线验证结果。

继续提供独立的 Image、board.dtb、rootfs.squashfs，以及配置、DTS、来源和校验文件。
IMG 解压后严格为 **67108864 字节**，包含 GPT、已补丁适配 W25Q512 的原厂启动程序、当前 OpenWrt 内核与
DTB、squashfs、原板 Factory 校准数据及可写 overlay 预留空间。
它是 SPI NOR **整片烧录原始镜像**，用于烧录器或已确认支持整片写入的 Loader 工具。
文件名中的 sysupgrade 不表示已适配 LuCI 或命令行 sysupgrade；本次没有修改平台在线升级脚本。

## 原厂启动方式与 W25Q512 二进制补丁

输入是用户提供的 `7916-read.bin` 和 `NSY-3568-Uart-powerOn.log`。
原备份为 32MiB，SHA256：

```text
e65e17db48e49de59ee3da7858f0582f6fd5e0bb26c2df65116a4ea6f56dd064
```

日志和原始 GPT 一致确认：loader 位于 0～1MiB，U-Boot 位于 1～3MiB，
Linux boot FIT 从 `0x00300000` 开始。原厂 kernel 使用 LZMA，FIT 将 DTB 和压缩内核
存放为外部组件，并用 SHA256 校验。启动介质布局采用 SPI NOR 的 GPT/FIT 格式。

`vendor-bootloader.bin.gz` 派生自原备份前 3MiB，其中保留原 DDR、SPL/U-Boot 指令、
ATF/OP-TEE 与启动 DTB。旧 SPL 的芯片表没有 `ef6020`，实机曾停在
`SPI NOR unrecognized JEDEC id bytes: ef, 60, 20`。
现在将两份 SPL 与 U-Boot 中的 `ef6019` 参数条目改用于 `ef6020`，容量改为
1024 个 64KiB 扇区，并更新相关 IDB/FIT 哈希，共改变 181 字节。
完整偏移、原始/补丁后哈希见 source.json；这是二进制补丁，没有重新编译启动程序。
打包器从该前缀生成镜像时，只重建前 34 个扇区的 MBR/GPT，其余字节保留补丁后的内容。
Linux FIT 沿用 /configurations/conf、fdt/kernel 组件名称和外部数据位置格式，
包含 Rockchip 使用的根节点 totalsize，并设置压缩类型和组件 SHA256。
LZMA 流与原厂一样使用 0x5d 属性字节和未知长度/EOS 编码。

内核 FIT 的加载/入口地址均为原厂实际使用的 **0x00280000**，
DTB 加载地址为 **0x08300000**。旧 U-Boot 会记录 kernel_addr_r，
再按 Image 头对齐最终入口；TEXT_OFFSET=0 的本次 6.6.99 内核重定位至 0x00200000。
曾使用的 FIT 地址 0x02000000 会与记录的搬移源不一致，导致内核解压后被错误覆盖。
打包器检查临时内核区域不会覆盖安全内存或 DTB。
2027-01-01 已在 W25Q512 板上验证：SPL/U-Boot 识别 64MiB，内核 6.6.99 启动并
挂载 NOR squashfs；不再出现 Flash ID 错误或旧 FIT 地址导致的 Synchronous Abort。

参考：[Rockchip FIT totalsize 读取](https://github.com/rockchip-linux/u-boot/blob/next-dev/common/image-fit.c)、
[Rockchip LZMA 解压实现](https://github.com/rockchip-linux/u-boot/blob/next-dev/lib/lzma/LzmaTools.c)。

## 64MiB NOR 分区

布局定义为 layout.json。准备脚本核对 DTS，最终打包器再次核对**已编译 DTB**中的分区。
所有边界按 64KiB 对齐，主备 GPT 均按新容量生成并校验。

| MTD 顺序 | 名称 | 起始偏移 | 大小 | 用途 |
| --- | --- | --- | --- | --- |
| 0 | loader | 0x00000000 | 1MiB | 原厂 DDR、已补丁 SPL 和主 GPT，Linux 只读 |
| 1 | uboot | 0x00100000 | 2MiB | 已补丁 U-Boot、原厂 ATF/OP-TEE，Linux 只读 |
| 2 | boot | 0x00300000 | 13MiB | 当前编译内核的 LZMA FIT，内含新 DTB |
| 3 | rootfs | 0x01000000 | 47MiB | squashfs 加首次启动生成的 JFFS2 overlay |
| 后续 | Factory | 0x03f00000 | 64KiB | 原板校准数据，Linux 只读 |
| 后续 | reserved | 0x03f10000 | 896KiB | 预留，Linux 只读 |
| 后续 | gpt-backup | 0x03ff0000 | 64KiB | 备份 GPT，Linux 只读 |

rootfs_data 会由 OpenWrt MTD squashfs 分割器动态生成，其后的实际 MTD 编号可能后移。
rootfs 本身为 mtdblock3，bootargs 更新为：

```text
console=ttyS2,1500000 root=/dev/mtdblock3 rootfstype=squashfs rootwait ro
```

启用 UART2，关闭与 ttyS2 冲突的厂商 FIQ debugger。
关闭命令行 MTD 分区解析，避免原厂 U-Boot 追加的旧 mtdparts 覆盖 DTB 新布局。
内核内置 SPI NOR/SFC/MTD/squashfs/JFFS2 和 rootfs_data 分割支持；根文件系统使用 squashfs。
关闭 4KiB 擦除优先选项，采用布局对应的 64KiB 擦除边界。

FIT 整体不超过 13MiB，位于前 16MiB 地址空间。
独立 raw Image 的检查上限仍为 24MiB；FIT 的 13MiB 是压缩后的限制。
47MiB rootfs 分区至少保留 **4MiB overlay**，所以 squashfs 文件最大 43MiB；超出会明确失败，
需要减少应用后重新编译，不会静默删除应用或截断文件。
打包器在 squashfs 之后的 64KiB 边界放置 OpenWrt 首次初始化标记，其余空闲字节填 0xff。

Factory 从原备份 0x01fe0000 原样迁移至 0x03f00000，其前 4096 字节与用户已提取的
mt7916_eeprom.bin 一致。镜像携带原板校准数据；其他实物板应使用各自的 Factory。
原厂 ParamBackup、Config_new、modules、buginfo 不复制到新系统。

## 已完成的验证与边界

- 原厂启动前缀及 Factory 的长度、来源 SHA256，启动前缀中 FIT 各组件 SHA256。
- 输出严格 64MiB；主/备 GPT 表头和数组 CRC、范围、重叠、镜像与 DTB 布局一致性。
- 新 FIT 的外部组件、LZMA 解压回读、内核和 DTB 地址范围。
- 原厂启动代码、rootfs、Factory 写入后逐字节比较，输出文件回读及 gzip 解压回读。
- 自动测试覆盖错误 DTB、旧 root 参数、错误格式、损坏 GPT/FIT、rootfs 超限。
- workflow 另用 unsquashfs 检查真实 rootfs，用 mkimage 解析生成的 FIT。

本地命令：

```text
python -m unittest discover -s tests -p test_g68_spinor.py -v
```

现有 CI 编译产物经二进制补丁与 FIT 地址修正后，已完成 W25Q512 板端启动验证。
更新后的打包器使用同一 kernel/DTB/rootfs，已重建出与实机测试 IMG 逐字节一致的镜像；
8 项离线测试通过。修改后的完整 GitHub 编译尚未重新运行，网口、无线和应用功能需另行验收。
首次启动另观察到 SFC 写入超时和 JFFS2 写入失败，根目录仍使用 RAM overlay；
可写层持久化尚未验收。还存在依赖 eMMC CID/分区的初始化脚本报错，需另行适配 NOR 启动。
完整 IMG 会覆盖对应 NOR 内容，应用配置采用全新 squashfs/JFFS2 布局。
