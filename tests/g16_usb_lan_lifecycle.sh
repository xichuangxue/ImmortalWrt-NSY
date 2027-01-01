#!/bin/bash
# Exercise the production policy against fake sysfs, netifd and UCI only.
set -euo pipefail
G16_USB_LAN_LIBRARY=1 source boards/g16-usb-lan/files/usr/bin/usb-lan
test_root=$(mktemp -d)
cleanup() {
    case "$test_root" in /tmp/tmp.*) rm -rf -- "$test_root" ;; *) exit 1 ;; esac
}
trap cleanup EXIT
SYS=$test_root/sys
FUNCTIONS=$test_root/functions.sh
mkdir -p "$SYS/class/net/br-lan/bridge" "$SYS/class/net/eth0" \
    "$SYS/class/net/eth2" "$SYS/bus/usb" "$SYS/devices/usb/1-1/1-1:1.0"
printf '1\n' > "$SYS/class/net/eth0/type"
printf '1\n' > "$SYS/class/net/eth2/type"
touch "$SYS/class/net/eth2/physical-usb"
printf '0bda\n' > "$SYS/devices/usb/1-1/idVendor"
printf '8152\n' > "$SYS/devices/usb/1-1/idProduct"
cat > "$FUNCTIONS" <<'EOF'
config_load() { :; }
config_foreach() { "$1" lan; "$1" customwan; }
config_get() {
    local value=
    [ "$2:$3" != customwan:device ] || value=$claimed
    eval "$1=\$value"
}
EOF
fake_driver=r8152
claimed=
lan_ready=1
add_ok=1
adds=0
ups=0
readlink() {
    local name="$2"
    case "$name" in
        "$SYS"/class/net/*/device)
            [ -f "${name%/*}/physical-usb" ] || return 1
            echo "$SYS/devices/usb/1-1/1-1:1.0" ;;
        "$SYS/devices/usb/1-1/1-1:1.0/subsystem") echo "$SYS/bus/usb" ;;
        "$SYS/devices/usb/1-1/1-1:1.0/driver") echo "$SYS/bus/usb/drivers/$fake_driver" ;;
        "$SYS"/class/net/*/master)
            [ -s "${name%/*}/master.name" ] || return 1
            echo "$SYS/devices/virtual/net/$(cat "${name%/*}/master.name")" ;;
        *) return 1 ;;
    esac
}
log() { echo "$*" >> "$test_root/events"; }
ip() {
    [ "$1 $2 $3 $5" = 'link set dev up' ]
    ups=$((ups + 1))
}
ubus() {
    [ "$1:$2" = call:network.interface.lan ]
    case "$3" in
        status) [ "$lan_ready" = 0 ] || echo '{"device":"br-lan"}' ;;
        add_device)
            adds=$((adds + 1))
            [ "$add_ok" = 1 ] || return 1
            echo br-lan > "$SYS/class/net/$dev/master.name"
            ;;
        *) return 1 ;;
    esac
}
jsonfilter() {
    local response
    response=$(cat)
    [ "$response" != '{"device":"br-lan"}' ] || echo br-lan
}

# Existing board Ethernet, virtual devices and shell metacharacters are ignored.
if eligible eth0 || eligible br-lan || eligible 'eth2;echo injected'; then exit 1; fi
attach eth0
[ "$adds" = 0 ] && [ "$ups" = 0 ]
scan
[ "$adds" = 1 ] && [ "$ups" = 1 ]
[ "$(cat "$SYS/class/net/eth2/master.name")" = br-lan ]
attach eth2
[ "$adds" = 2 ]

# A reinserted adapter may receive a different name; LAN restart loses membership.
mv "$SYS/class/net/eth2" "$test_root/detached"
scan
[ "$adds" = 2 ]
mv "$test_root/detached" "$SYS/class/net/eth9"
rm -f "$SYS/class/net/eth9/master.name"
scan
[ "$adds" = 3 ]
rm -f "$SYS/class/net/eth9/master.name"
scan
[ "$adds" = 4 ]

# Respect any explicitly configured WAN name and ports owned by another bridge.
claimed=eth9
attach eth9
[ "$adds" = 4 ]
claimed=
echo br-guest > "$SYS/class/net/eth9/master.name"
attach eth9
[ "$adds" = 4 ]
rm -f "$SYS/class/net/eth9/master.name"
fake_driver=ax88179_178a
attach eth9
[ "$adds" = 5 ]

# The Realtek CDC fallback is accepted; arbitrary USB modem/tether drivers are not.
fake_driver=cdc_ether
eligible eth9
echo 1234 > "$SYS/devices/usb/1-1/idVendor"
if eligible eth9; then exit 1; fi
fake_driver=rndis_host
if eligible eth9; then exit 1; fi
fake_driver=r8152
rm -f "$SYS/class/net/eth9/master.name"
lan_ready=0
if attach eth9; then exit 1; fi
[ "$adds" = 5 ]
lan_ready=1
add_ok=0
if attach eth9; then exit 1; fi
[ "$adds" = 6 ] && [ ! -e "$SYS/class/net/eth9/master.name" ]
echo 'USB insertion, renaming, LAN reload, driver filters and WAN isolation passed'
