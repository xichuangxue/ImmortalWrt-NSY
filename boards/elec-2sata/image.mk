define Build/elec-2sata-boot
	rm -fR $@.boot
	mkdir -p $@.boot
	$(CP) $(IMAGE_KERNEL) $@.boot/kernel.img
	$(CP) $(KDIR)/image-rk3568-elec-2sata.dtb $@.boot/rockchip.dtb
	mkimage -A arm -O linux -T script -C none -a 0 -e 0 \
		-d elec-2sata.bootscript $@.boot/boot.scr
endef

define Build/elec-2sata-img
	test "$$(stat -c %s $(STAGING_DIR_IMAGE)/$(UBOOT_DEVICE_NAME)-u-boot-rockchip.bin)" -le 33521664
	$(call Build/pine64-img)
endef

define Device/elec_2sata
  DEVICE_VENDOR := ELEC
  DEVICE_MODEL := RK3568 Dual SATA eMMC
  SOC := rk3568
  DEVICE_DTS := rockchip/rk3568-elec-2sata
  SUPPORTED_DEVICES := rockchip,rk3568-evb1-ddr4-v10-linux-spi-nor
  UBOOT_DEVICE_NAME := elec-2sata-rk3568
  KERNEL := kernel-bin
  KERNEL_INSTALL := 1
  IMAGE/sysupgrade.img.gz := elec-2sata-boot | elec-2sata-img | gzip | append-metadata
  DEVICE_PACKAGES := kmod-ata-ahci-dwc kmod-ata-ahci kmod-nvme kmod-phy-realtek kmod-switch-rtl8367b swconfig
endef
TARGET_DEVICES += elec_2sata
