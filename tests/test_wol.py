import socket

import pytest

from idler import wol


def test_magic_packet_layout():
    packet = wol.magic_packet("aabbccddeeff")
    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert packet[6:] == bytes.fromhex("aabbccddeeff") * 16


def test_magic_packet_rejects_short_mac():
    with pytest.raises(ValueError):
        wol.magic_packet("aabb")


def test_send_delivers_packet():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(2)
        wol.send("aabbccddeeff", "127.0.0.1", receiver.getsockname()[1])
        assert receiver.recv(200) == wol.magic_packet("aabbccddeeff")
