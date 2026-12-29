# RK3568 双 SATA 板：原厂 DTS 的 Linux 6.1 绑定适配

Linux DTS 以原厂文件为基础，仅适配 Linux 6.1 的 PCIe 绑定和标准串口。
内核、rootfs、应用和 U-Boot/SPL 由本项目的 OpenWrt 源码编译，生成 eMMC 镜像。
这次修改没有切换 workflow 的内核版本；当前上游源码仍选择 Linux 6.6。

## 原厂 DTS

原始文件来自：

`E:/tmp/2sata-3568/extracted/rk3568-2sata.dts`

原始文件 SHA256：`959c651393c2f20d4b76539c9075528efeacc59b1e7bde44efda79c7b8435043`

原件保存在 `reference/rk3568-2sata-vendor.dts`。
构建使用 `dts/rk3568-elec-2sata.dts`，适配后的 SHA256 记录在 `source.json`。
PMIC、CPU PWM 调压、SATA0/SATA2、USB、RGMII、PCIe 复位和供电引脚保持原厂描述。
根节点 model/compatible 含 SPI NOR 是原厂留下的名称，也保持原样；
网络初始化与镜像 supported_devices 已按原厂 compatible 匹配。

与原厂的差异保存在 `linux-6.1-dts.patch`，构建用 DTS 已包含这些改动，无需重复应用。

| 修改位置 | 修改内容 |
| --- | --- |
| PCIe3x2 控制器 | 按主线 6.1 RK3568 定义设置 DBI/APB/config 三组资源及 MEM/IO ranges，移除旧 num-viewport 属性 |
| PCIe3 PHY | data-lanes 从 1,2 改为 1,1，聚合为一个 Gen3 x2 接口；保持 PCIe3x1 disabled |
| UART2 | serial@fe660000 设为 okay，控制台 ttyS2、1500000 波特率、8N1 |
| chosen / FIQ | stdout-path 指向 serial2，bootargs 使用 ttyS2，fiq-debugger 设为 disabled |

PCIe 资源参考 [Linux v6.1 rk3568.dtsi](https://github.com/torvalds/linux/blob/v6.1/arch/arm64/boot/dts/rockchip/rk3568.dtsi)，
聚合模式参考 [Linux v6.1 PCIe3 PHY 驱动](https://github.com/torvalds/linux/blob/v6.1/drivers/phy/rockchip/phy-rockchip-snps-pcie3.c)。
主线 6.1 的配置空间位于 0x3bf000000，大小 16 MiB；不再把配置空间混在 ranges 中。
原厂 bus-range 和 ITS msi-map 保留。

构建前分别校验原始和适配 DTS 的 SHA256，并编译检查 SATA、eMMC、PCIe 聚合和串口设置。
镜像中的 `rockchip.dtb` 和单独上传的 DTB 都从这份 DTS 编译。
UART2/FIQ 设置直接写入适配 DTS 和编译的 DTB，启动脚本不再临时修改这两个节点。
U-Boot 仍正常设置内存信息和 eMMC 根分区启动参数。

原厂 Linux DTS 不直接作为 U-Boot 2024.10 自身的控制设备树。
`boards/elec-2sata/rk3568-elec-2sata-uboot.dts` 和 `*-u-boot.dtsi`
仅用于编译本项目的 U-Boot/SPL，配置 eMMC、RK809 和 PWM CPU 供电，
不会替换 Linux 的原厂设备树。

## 提交和运行

一起提交以下文件，然后在 GitHub Actions 中运行 **elec-2sata**：

- `.github/workflows/elec-2sata.yml`
- `configs/elec-2sata.config`
- `dts/rk3568-elec-2sata.dts`
- `boards/elec-2sata/` 整个目录
- `scripts/prepare-elec-2sata.py`
- `patches/bd-one/010-binutils-host-zstd.patch`（复用现有工具链修复）

保留仓库已有的 `diy-mini.sh`、`configfiles/`、`scripts/init-settings.sh`
和 `scripts/preset-clash-core.sh`。不需要上传原厂 NOR dump、原厂 kernel/rootfs。
workflow 使用 ubuntu-22.04、独立编译缓存和内置 GITHUB_TOKEN；
无须手动设置 ACCESS_TOKEN，仓库须允许 Actions 写入 Release。
应用沿用现有 BD-One 配置，包括 Docker、hd-idle、Aria2 和 NFS。

## 网口与驱动兼容

默认 network_mode=lan：交换芯片端口 0～3 与独立 GMAC1 网口均加入 LAN，
管理地址沿用 192.168.1.1。选择 router 时，交换芯片端口 0 为 WAN，
端口 1～3 与 GMAC1 为 LAN。机壳网口编号仍需实测确认。

准备脚本在当前交换芯片驱动中兼容原厂 realtek,mdio 属性，
不再把 DTS 改写为 mii-bus。原厂 DTS 未提供当前 swconfig 驱动所需的
CPU 口/extif 参数，脚本在驱动中为该 compatible 设置首版默认值：
CPU port 7、extif2、RGMII、TX delay 1 / RX delay 0。
这些默认值没有经过新内核实机验证；若芯片可识别但转发不通，需核对连线及延时。
原厂 MAC TX delay 0x3c / 0x4f 保持原值。

## 产物

- `*-elec_2sata-squashfs-sysupgrade.img.gz`：项目布局的完整 eMMC 磁盘镜像。
- `Image`、`rk3568-elec-2sata.dtb`、适配后的 DTS。
- `rootfs.squashfs`、`rootfs.tar.gz`。
- 本项目编译的 `u-boot-rockchip.bin`、最终配置、来源与 SHA256 校验文件。

镜像沿用当前源码的 pine64-img：前部预留启动区，启动分区 64 MiB、
系统分区 512 MiB，另生成 2048 MiB ext4 数据分区，经 fstab 挂到 /mnt/emmc。
系统分区尾部空间由 fstools 作为可写 overlay 使用；eMMC 剩余空间不会自动扩容。
首次写入完整镜像会替换原有分区布局和相应数据，需先备份。

## 验证范围

原厂 DTS 来自 Linux 5.10，当前项目内核为 6.6。
**DTS 能编译不代表全部厂商绑定已经兼容新驱动。**
本次完成上述 PCIe/UART 的 6.1 绑定适配，并保留交换芯片兼容处理，
没有移植全部厂商 5.10 驱动；剩余外设及 PCIe 的实际 Gen3 x2 链路仍需上板验证。
U-Boot 使用项目源码提供的 DDR TPL/ATF，DDR 训练和 eMMC 首次启动也需验证。
尚未完成 GitHub 全量编译或上板启动。
