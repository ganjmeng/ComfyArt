import ipaddress
import socket
import sys

import pytest


def check(host):
    if host in (None, "localhost"):
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    raise AssertionError("External network is disabled for this fixture run")


def guard(method):
    def local(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0])
        return method(sock, address)
    return local


resolve = socket.getaddrinfo


def get_local_address(host, *args, **kwargs):
    check(host)
    return resolve(host, *args, **kwargs)


socket.socket.connect = guard(socket.socket.connect)
socket.socket.connect_ex = guard(socket.socket.connect_ex)
socket.getaddrinfo = get_local_address
raise SystemExit(pytest.main(sys.argv[1:]))
