from __future__ import annotations

import socket


def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(mac)
    if len(raw) != 6:
        raise ValueError(f"invalid MAC address: {mac!r}")
    return b"\xff" * 6 + raw * 16


def send(mac: str, broadcast: str = "255.255.255.255", port: int = 9) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(magic_packet(mac), (broadcast, port))
