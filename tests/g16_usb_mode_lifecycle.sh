#!/bin/bash
# Mock configfs/sysfs/mounts and daemon control. Never access real USB devices.
set -euo pipefail
G16_USB_MODE_LIBRARY=1 source boards/g16-usb-adb/files/usr/bin/usb-mode
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT
SYS=$test_root/sys
CONFIG=$test_root/config
FFS=$test_root/ffs
PID=$test_root/adbd.pid
ADBD=$test_root/adbd
events=$test_root/events
mkdir -p "$SYS/class/usb_role/fcc00000.usb-role-switch" \
    "$SYS/class/gpio/g16-otg-vbus" "$SYS/class/udc/fcc00000.usb" \
    "$SYS/firmware/devicetree/base" "$CONFIG/usb_gadget"
printf 'host\n' > "$SYS/class/usb_role/fcc00000.usb-role-switch/role"
printf '1\n' > "$SYS/class/gpio/g16-otg-vbus/value"
printf 'g16-test\n' > "$SYS/firmware/devicetree/base/serial-number"
printf '#!/bin/sh\nexit 0\n' > "$ADBD"
chmod +x "$ADBD"
port_paths
running=0
is_mounted=0
fail_start=0
mounted() { [ "$is_mounted" = 1 ]; }
mount() {
    [ "$1" = -t ] && [ "$2" = functionfs ]
    [ "$(cat "$ROLE")" = device ] && [ "$(cat "$VBUS")" = 0 ]
    is_mounted=1
    touch "$FFS/ep0"
    echo mount >> "$events"
}
umount() {
    [ "$running" = 0 ] && [ -z "$(cat "$GADGET/UDC" 2>/dev/null)" ]
    is_mounted=0
    rm -f "$FFS/ep0" "$FFS/ep1" "$FFS/ep2"
    echo umount >> "$events"
}
start-stop-daemon() {
    case " $* " in
        *' -S '*)
            [ "$is_mounted" = 1 ] && [ "$(cat "$VBUS")" = 0 ]
            [ "$fail_start" = 0 ] || return 1
            running=1
            echo 123 > "$PID"
            touch "$FFS/ep1" "$FFS/ep2"
            echo start >> "$events"
            ;;
        *' -t '*) [ "$running" = 1 ] ;;
        *)
            [ -z "$(cat "$GADGET/UDC" 2>/dev/null)" ] && [ "$(cat "$VBUS")" = 0 ]
            running=0
            echo stop >> "$events"
            ;;
    esac
}
eval "$(declare -f set_role | sed '1s/set_role/original_set_role/')"
set_role() {
    [ "$running" = 0 ] && [ "$is_mounted" = 0 ] && [ "$(cat "$VBUS")" = 0 ]
    echo "role:$1" >> "$events"
    original_set_role "$1"
}

switch_mode adb
[ "$(cat "$ROLE")" = device ] && [ "$(cat "$VBUS")" = 0 ]
[ "$(cat "$GADGET/UDC")" = fcc00000.usb ] && [ "$running" = 1 ]
switch_mode host
[ "$(cat "$ROLE")" = host ] && [ "$(cat "$VBUS")" = 1 ]
[ "$running" = 0 ] && [ "$is_mounted" = 0 ]
[ -z "$(cat "$GADGET/UDC")" ]
switch_mode device
switch_mode adb
[ "$running" = 1 ] && [ "$(cat "$VBUS")" = 0 ]
switch_mode off
[ "$running" = 0 ] && [ "$is_mounted" = 0 ] && [ "$(cat "$VBUS")" = 0 ]

# Failed daemon start must not leave VBUS on or a bound/mounted gadget.
fail_start=1
if switch_mode adb; then
    echo 'Expected failed adbd start' >&2
    exit 1
fi
[ "$running" = 0 ] && [ "$is_mounted" = 0 ]
[ -z "$(cat "$GADGET/UDC")" ] && [ "$(cat "$VBUS")" = 0 ]

# Do not choose another controller or operate on an ambiguous role switch.
mv "$SYS/class/usb_role/fcc00000.usb-role-switch" "$SYS/class/usb_role/fd000000.usb-role-switch"
if port_paths; then exit 1; fi
mv "$SYS/class/usb_role/fd000000.usb-role-switch" "$SYS/class/usb_role/fcc00000.usb-role-switch"
mkdir -p "$SYS/class/usb_role/fcc00000-other"
touch "$SYS/class/usb_role/fcc00000-other/role"
if port_paths; then exit 1; fi
echo 'Lifecycle, failure cleanup and controller isolation passed'
