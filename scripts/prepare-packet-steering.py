#!/usr/bin/env python3
"""Install the shared wireless worker affinity hook into an OpenWrt image."""
import argparse
from pathlib import Path
import re

REPO = Path(__file__).resolve().parent.parent
HOOK = Path('usr/libexec/platform/packet-steering.sh')


def prepare(source):
    source = Path(source).resolve()
    target = source / 'target/linux/rockchip'
    if not (target / 'Makefile').is_file():
        raise ValueError(f'Not a Rockchip OpenWrt checkout: {source}')
    netifd = source / 'package/network/config/netifd/files'
    init = netifd / 'etc/init.d/packet_steering'
    generic = netifd / 'usr/libexec/network/packet-steering.uc'
    text = init.read_text(encoding='utf-8')
    for required in (HOOK.as_posix(), '/usr/libexec/network/packet-steering.uc', 'steering_flows'):
        if required not in text:
            raise ValueError(f'packet_steering init interface changed; review missing {required}')
    if not generic.is_file():
        raise ValueError('Missing generic packet-steering.uc; cannot preserve the existing policy')
    config = source / '.config'
    config_text = config.read_text(encoding='utf-8')
    runtime = (REPO / 'configfiles/packet-steering.sh').read_bytes()
    if b'\r' in runtime:
        raise ValueError('packet-steering.sh requires LF line endings')
    destination = source / 'files' / HOOK
    # Review conflicts rather than overwriting an unrelated platform policy.
    candidates = [destination, source / 'package/base-files/files' / HOOK,
                  netifd / HOOK, target / 'base-files' / HOOK,
                  target / 'armv8/base-files' / HOOK]
    for candidate in candidates:
        if candidate.is_symlink():
            raise ValueError(f'Existing platform steering symlink requires review: {candidate}')
        if candidate.exists() and candidate.read_bytes() != runtime:
            raise ValueError(f'Existing platform steering script requires review/merge: {candidate}')
    # A standalone taskset avoids depending on each profile's BusyBox options.
    config_text = re.sub(r'^(?:CONFIG_PACKAGE_taskset=.*|# CONFIG_PACKAGE_taskset is not set)\n?',
                         '', config_text, flags=re.M).rstrip() + '\nCONFIG_PACKAGE_taskset=y\n'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(runtime)
    destination.chmod(0o755)
    with config.open('w', encoding='utf-8', newline='\n') as handle:
        handle.write(config_text)
    print(f'Installed shared WLAN packet steering: {destination}')
    print('Selected taskset; all boards use PHY/netdev detection, default WLAN worker CPU=2')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('openwrt', type=Path)
    args = parser.parse_args()
    try:
        prepare(args.openwrt)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Packet steering preparation failed: {error}\n')


if __name__ == '__main__':
    main()
