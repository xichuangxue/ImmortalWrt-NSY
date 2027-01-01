include $(TOPDIR)/rules.mk

# Device daemon, using the same non-Android port as Buildroot android-tools.
PKG_NAME:=g16-adbd
PKG_VERSION:=4.2.2-git20130218
PKG_RELEASE:=1
PKG_SOURCE:=android-tools_4.2.2+git20130218.orig.tar.xz
PKG_SOURCE_URL:=https://sources.buildroot.net/android-tools https://launchpad.net/ubuntu/+archive/primary/+files
PKG_HASH:=9bfba987e1351b12aa983787b9ae4424ab752e9e646d8e93771538dc1e5d932f
PKG_BUILD_DIR:=$(BUILD_DIR)/android-tools
PKG_BUILD_PARALLEL:=1
PKG_LICENSE:=Apache-2.0 BSD-2-Clause BSD-3-Clause
PKG_LICENSE_FILES:=debian/copyright

include $(INCLUDE_DIR)/package.mk

define Download/g16-adbd-debian
  FILE:=android-tools_4.2.2+git20130218-3ubuntu41.debian.tar.gz
  URL:=https://sources.buildroot.net/android-tools https://launchpad.net/ubuntu/+archive/primary/+files
  HASH:=73c3078de3e44d8a3cadf7a360863c63155d9d558c2f0933cf38ad901a3f5998
endef
$(eval $(call Download,g16-adbd-debian))

define Package/g16-adbd
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=USB-only Android Debug Bridge device daemon for G16
  DEPENDS:=+zlib +libopenssl +libpthread +flock
  URL:=https://github.com/buildroot/buildroot/tree/2024.02.x/package/android-tools
endef

define Build/Prepare
	$(PKG_UNPACK)
	gzip -dc $(DL_DIR)/android-tools_4.2.2+git20130218-3ubuntu41.debian.tar.gz | tar -xf - -C $(PKG_BUILD_DIR)
	$(call PatchDir,$(PKG_BUILD_DIR),$(PKG_BUILD_DIR)/debian/patches,)
	$(Build/Patch)
	$(CP) ./compat $(PKG_BUILD_DIR)/
endef

define Build/Configure
endef

define Build/Compile
	mkdir -p $(PKG_BUILD_DIR)/build-adbd
	+$(MAKE) $(TARGET_CONFIGURE_OPTS) -C $(PKG_BUILD_DIR)/build-adbd \
		-f $(PKG_BUILD_DIR)/debian/makefiles/adbd.mk SRCDIR=$(PKG_BUILD_DIR) \
		CFLAGS="$(TARGET_CFLAGS) $(TARGET_CPPFLAGS) -I$(PKG_BUILD_DIR)/compat" \
		LDFLAGS="$(TARGET_LDFLAGS)" LIBS="-lpthread -lz -lcrypto"
endef

define Package/g16-adbd/install
	$(INSTALL_DIR) $(1)/usr/sbin
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/build-adbd/adbd $(1)/usr/sbin/adbd
endef

$(eval $(call BuildPackage,g16-adbd))
