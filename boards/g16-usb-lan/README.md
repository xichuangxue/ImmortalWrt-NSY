# G16 Plus USB 网卡自动加入 LAN

由 `.github/workflows/nsy-g16-plus.yml` 集成。USB 网卡插入后，内核加载对应驱动并
生成网络接口；热插拔脚本将接口设为 UP，再通过 netifd 加入 `network.lan`
对应的网桥。当前默认网桥为 `br-lan`，地址为 `192.168.1.1/24`。
USB 网卡作为 LAN 桥端口使用，共用已有 LAN 的 DHCP 和防火墙配置，不单独运行 DHCP 客户端。

## 驱动配置

`configs/g16-plus-docker.config` 新增：

```diff
-# CONFIG_PACKAGE_kmod-usb-net is not set
+CONFIG_PACKAGE_kmod-usb-net=y
-# CONFIG_PACKAGE_kmod-usb-net-asix-ax88179 is not set
+CONFIG_PACKAGE_kmod-usb-net-asix-ax88179=y
-# CONFIG_PACKAGE_kmod-usb-net-cdc-ether is not set
+CONFIG_PACKAGE_kmod-usb-net-cdc-ether=y
-# CONFIG_PACKAGE_kmod-usb-net-rtl8152 is not set
+CONFIG_PACKAGE_kmod-usb-net-rtl8152=y
```

- RTL8152/RTL8153：`CONFIG_USB_RTL8152`，模块 `r8152.ko`。
- ASIX AX88179/AX88178A：`CONFIG_USB_NET_AX88179_178A`，模块 `ax88179_178a.ko`。
- USB Ethernet 基础模块 `usbnet.ko`，以及 Realtek CDC Ethernet 配置所用的 `cdc_ether.ko`。
- OpenWrt `make defconfig` 自动选择 MII、PHY、Realtek 固件和 NCM 等依赖。
  `kmod-usb-net-rtl8152-vendor` 保持关闭，使用当前 Linux 源码中的原生驱动。

这里的包选项 `=y` 表示模块随固件安装；内核驱动通常为 `=m`，由模块加载规则
自动加载，不是要求内核中必须静态内建 `=y`。

## 自动加桥规则

部署文件：

| 文件 | 功能 |
| --- | --- |
| `/usr/bin/usb-lan` | 识别 USB 网卡、启用接口、通过 netifd 加入 LAN，提供诊断命令 |
| `/etc/hotplug.d/net/95-usb-lan` | 网卡出现或重命名时处理接口 |
| `/etc/hotplug.d/iface/95-usb-lan` | LAN ifup/ifupdate 后重新扫描，处理网络重载 |
| `/etc/init.d/usb-lan`、`S99usb-lan` | 开机补扫已经插着的 USB 网卡 |

不依赖 `eth2` 等固定名称，也不限定 USB 控制器；有 USB host 能力的接口均可使用。
仅自动接纳 `r8152`、`ax88179_178a`，以及 VID:PID 为 `0bda:8152` / `0bda:8153`
的 `cdc_ether` 回退配置。板载以太网、无线网卡、虚拟接口和其他 USB 网络设备不会匹配。
如果该接口已经明确配置给其他逻辑网络（包括自定义名称的 WAN），或已经加入另一个桥，
脚本会跳过它。网络配置使用标准的 `network.lan.device=br-lan` 类型；带 VLAN 子接口
等自定义拓扑需要另外调整。

使用 netifd 的 `network.interface.lan add_device` 管理动态桥成员，重复处理同一个
接口可安全执行。拔出时由内核/netifd 清理设备；重插时按新的实际接口名加入。
脚本不会在每次插拔时执行 `uci commit`，也不需要重启整个 network 服务。
相关实现已对照项目固定版本的
[netifd 桥热插拔处理](https://github.com/openwrt/netifd/blob/ea01ed41f3212ecbe000422f3c122a01b93fe874/bridge.c#L916)。

## 与默认 ADB 模式配合

前面配置的 `fcc00000.usb` 口开机默认是 USB device + ADB。要在这个口使用 USB 网卡，
先通过串口或 SSH 切成 host：

```sh
usb-mode host
# 插入 RTL8152 或 AX88179 网卡后应自动启用并加入 br-lan
usb-lan status
ip link show master br-lan
logread -e usb-lan
```

`usb-lan scan` 可手动补扫已插着的网卡。`usb-mode adb` 切回 ADB；每次重启恢复
原先的默认 ADB 模式，USB 网卡需要再次切换为 host。

## workflow 检查和上传文件

`prepare-g16-usb-lan.py` 在准备源码及 DIY/通用 files 处理后部署脚本。
workflow 创建开机启动链接；缓存键包含新脚本、覆盖目录和配置的哈希。
`make defconfig` 后检查驱动包确实选为 `=y`；编译后检查最终内核驱动、安装的
`.ko`、模块自动加载规则及热插拔/开机脚本，缺少任何一项便在发布前失败。

在已经应用前面 ADB 修改的仓库中，需更新：

```text
.github/workflows/nsy-g16-plus.yml
configs/g16-plus-docker.config
scripts/prepare-g16-usb-lan.py
boards/g16-usb-lan/                  # 整个目录
tests/test_g16_usb_lan.py
tests/g16_usb_lan_lifecycle.sh
```

全量交付包同时包含前面的 `boards/g16-usb-adb/` 和 `prepare-g16-usb-adb.py` 等依赖。
修改其他板型的 workflow 不在本次范围内。

本地验证：

```sh
python -m unittest discover -s tests -p 'test_g16_usb_*.py' -v
```

目前通过 10 项测试，包括 ADB 既有测试，以及 USB 网卡识别、接口改名、LAN 重载、
重复加入、WAN 隔离、驱动模块安装和自启动规则检查。热插拔测试使用模拟 sysfs/netifd。
尚未完成 GitHub 完整编译和新镜像烧录后的网卡/DHCP 验证；当前串口设备缺少对应驱动，
本次没有向设备安装文件或更改其网络配置。
