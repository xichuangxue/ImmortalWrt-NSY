#!/bin/sh
# Run generic steering, then move WLAN workers away from the eth0 IRQ CPU.
# Shared by all workflows; identify PHY/netdev tasks, never fixed PIDs/IRQs.

STEERING_GENERIC=/usr/libexec/network/packet-steering.uc
STEERING_SYS=/sys
STEERING_PROC=/proc

steer_wireless_tasks() {
    local cpu="${1:-2}" mask dev phy interface link comm name pid
    case "$cpu" in ''|*[!0-9]*) return 0 ;; esac
    # The deployed RK3568 policy uses CPU2. Check online state before binding.
    [ "$cpu" -le 30 ] 2>/dev/null || return 0
    [ -d "$STEERING_SYS/devices/system/cpu/cpu$cpu" ] || return 0
    if [ -f "$STEERING_SYS/devices/system/cpu/cpu$cpu/online" ]; then
        [ "$(cat "$STEERING_SYS/devices/system/cpu/cpu$cpu/online")" = 1 ] || return 0
    fi
    command -v taskset >/dev/null 2>&1 || return 0
    mask="$(printf '%x' "$((1 << cpu))")"
    for dev in "$STEERING_SYS"/class/ieee80211/phy*; do
        [ -d "$dev" ] || continue
        phy="${dev##*/}"
        for comm in "$STEERING_PROC"/[0-9]*/comm; do
            [ -r "$comm" ] || continue
            IFS= read -r name < "$comm" || continue
            case "$name" in
                "napi/$phy-"*|"mt76-tx $phy") ;;
                *) continue ;;
            esac
            pid="${comm%/comm}"; pid="${pid##*/}"
            taskset -p "$mask" "$pid" >/dev/null 2>&1 || :
        done
        # Some drivers use interface names rather than PHY names for NAPI.
        for interface in "$STEERING_SYS"/class/net/*; do
            [ -d "$interface" ] || continue
            link="$(readlink -f "$interface/phy80211" 2>/dev/null)" || continue
            [ "${link##*/}" = "$phy" ] || continue
            interface="${interface##*/}"
            for comm in "$STEERING_PROC"/[0-9]*/comm; do
                [ -r "$comm" ] || continue
                IFS= read -r name < "$comm" || continue
                case "$name" in "napi/$interface-"*) ;; *) continue ;; esac
                pid="${comm%/comm}"; pid="${pid##*/}"
                taskset -p "$mask" "$pid" >/dev/null 2>&1 || :
            done
        done
    done
}

packet_steering_main() {
    local flows option cpu
    flows="$(uci -q get 'network.@globals[0].steering_flows')"
    if [ "${flows:-0}" -gt 0 ] 2>/dev/null; then
        "$STEERING_GENERIC" -l "$flows" "$@" || return $?
    else
        "$STEERING_GENERIC" "$@" || return $?
    fi
    # Honor disable and generic dry-run requests before applying any override.
    for option in "$@"; do
        case "$option" in 0|-n) return 0 ;; esac
    done
    cpu="$(uci -q get 'network.@globals[0].wifi_task_cpu')"
    steer_wireless_tasks "${cpu:-2}"
}

# Tests source these functions against synthetic sysfs/procfs, without hardware.
if [ "${PACKET_STEERING_LIBRARY:-0}" != 1 ]; then
    packet_steering_main "$@"
fi
