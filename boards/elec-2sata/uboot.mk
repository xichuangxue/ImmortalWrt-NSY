define U-Boot/elec-2sata-rk3568
  $(U-Boot/rk3568/Default)
  NAME:=ELEC RK3568 Dual SATA eMMC
  BUILD_DEVICES:=elec_2sata
endef
UBOOT_TARGETS += elec-2sata-rk3568

# The board uses OF_UPSTREAM; register it in that DT directory as well.
define Build/Prepare
	$(call Build/Prepare/Default)
	printf '%s\n' 'dtb-y += rk3568-elec-2sata.dtb' >> $(PKG_BUILD_DIR)/dts/upstream/src/arm64/rockchip/Makefile
endef
