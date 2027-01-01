# G16 Plus：指定 USB 口默认运行 ADB

仅由 `.github/workflows/nsy-g16-plus.yml` 启用。前面插拔 USB 网卡确认的接口对应
`fcc00000.usb`（原来的 `usb 1-1`），USB2 PHY 为 `usb2phy0_otg`。
设备端程序名称是 **adbd**；电脑运行的 `adb server` 是另一端。

## 使用

重新编译并烧录该 workflow 的完整镜像。仅更新脚本或 DTB 无法给旧 host-only
内核增加设备模式驱动。每次开机默认进入 ADB，运行时切换不保存到下次开机。

在设备串口或 SSH 终端执行：

```sh
usb-mode status
usb-mode host     # 作为 USB 主机，连接 U 盘、USB 网卡等
usb-mode adb      # USB device + adbd；device 是 adb 的别名
usb-mode off      # 停止 adbd、解绑 gadget、关闭本机 VBUS 输出
```

切到 host 会断开已有 ADB 连接，所以建议通过串口或 SSH 切换。
默认启动服务为 `/etc/init.d/g16-usb-adb`。默认 ADB 仅通过 USB 提供 root shell、
文件上传和下载，不要求 Android 弹窗授权；没有 TCP 5037/5555 自动监听或回退。
需要 ADB 模式时用数据线将已确认的接口接到电脑：

```sh
adb devices
adb shell uname -a
adb push test.txt /tmp/test.txt
adb pull /tmp/test.txt
```

Windows 若只显示未知 ADB 设备，需要安装兼容的 Android ADB/WinUSB 驱动。
USB VID:PID 为 `18d1:d002`。此版设备端支持 USB 2.0 高速模式；切回 host 时保留
控制器的 USB 3.0 能力。该设置本身不能消除之前 USB 网卡插拔出现的 `-71` 错误。

## 改动范围和供电

- `g16-usb-adb.dtsi` 在编译源码原有 G16 DTS 末尾引入，只覆盖该 USB 控制器、
  OTG PHY 的供电引用和 GPIO0_A5。不复制工作目录里的 G16-Pro DTS，也不改 PCIe/RGMII。
- 内核由固定 host 改为 DWC3 dual role，内建 configfs、libcomposite、FunctionFS。
  同时调整 OpenWrt `usb-dwc3` 包的 KCONFIG，避免它重新强制 host-only。
- `950-dwc3-g16-userspace-role.patch` 仅对声明 `nsy,userspace-role-switch` 的控制器
  开放 `/sys/class/usb_role/*fcc00000*/role` 写入。
- 原先 OTG VBUS 固定供电改为 OpenWrt named GPIO export `g16-otg-vbus`，内核初始化
  默认输出 0。脚本切 device 前关闭 VBUS；切 host 时先解绑 gadget、停止 adbd、
  卸载 FunctionFS，确认 host 角色后才打开 VBUS。
- VBUS GPIO 的接线依据现有板级 DTS（GPIO0_A5，高有效），尚需新固件实机验证。
  U-Boot 阶段仍使用原来的启动程序，尚未验证其 USB 供电状态；首次接电脑前应测量
  VBUS/确认供电隔离，不能仅凭 GPIO 配置保证板上的电源开关具备反向隔离。

`adbd/` 是独立的 OpenWrt 软件包 `g16-adbd`，不会覆盖原来的电脑端 `adb` 包。
源码使用 Buildroot 所用的 Android tools 4.2.2 Linux 移植；两个下载归档均固定
SHA256，先应用 Debian series，再应用随项目提供的 Buildroot 补丁，最后应用
`0100-usb-only.patch`，去掉 daemon 的本地 server/TCP 回退；保留 ADB 服务内部初始化。
musl 声明包装放在 `compat/sys/cdefs.h`；使用动态 zlib/OpenSSL 链接，不依赖 libcrypt。

来源：
- [Buildroot android-tools 配方](https://github.com/buildroot/buildroot/blob/2024.02.x/package/android-tools/android-tools.mk)
- [Buildroot 源码校验值](https://github.com/buildroot/buildroot/blob/2024.02.x/package/android-tools/android-tools.hash)
- [Buildroot Linux/musl 适配补丁](https://github.com/buildroot/buildroot/tree/2024.02.x/package/android-tools)
- [Linux 6.6 DWC3 角色切换](https://github.com/torvalds/linux/blob/v6.6/drivers/usb/dwc3/drd.c)

## 上传到 GitHub 的文件

```text
.github/workflows/nsy-g16-plus.yml
configs/g16-plus-docker.config
scripts/prepare-g16-usb-adb.py
boards/g16-usb-adb/              # 整个目录，包括 adbd/patches 和 files
tests/test_g16_usb_adb.py        # 建议同时上传
tests/g16_usb_mode_lifecycle.sh
```

不需要上传临时下载的源码、串口记录或修改其他板子的 workflow。
工具链缓存键包含此目录及 helper/config 的哈希，避免复用旧 USB 内核配置。
workflow 在上传前检查最终内核选项、adbd、切换脚本和默认启动链接。

本地检查：`python -m unittest discover -s tests -p test_g16_usb_adb.py -v`。
当前检查覆盖源码准备的幂等性、配置覆盖、禁用网络监听的补丁以及模拟角色切换；
不能替代 GitHub 上完整的 AArch64/musl 编译和烧录后的电气/枚举测试。
