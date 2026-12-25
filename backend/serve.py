"""Dual-stack (IPv4 + IPv6) launcher for Disklavier Studio so both LAN IPs and .local hostnames work everywhere."""

from __future__ import annotations

import asyncio
import os
import socket
import uvicorn

from backend.main import app


def create_dual_stack_sockets(port: int) -> list[socket.socket]:
    sockets: list[socket.socket] = []

    # IPv4 listener (0.0.0.0)
    s4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s4.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s4.bind(("0.0.0.0", port))
    s4.listen(128)
    s4.setblocking(False)
    sockets.append(s4)

    # IPv6 listener (:: with IPV6_V6ONLY=1 so it coexists cleanly with IPv4 on macOS)
    try:
        s6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        s6.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        s6.bind(("::", port))
        s6.listen(128)
        s6.setblocking(False)
        sockets.append(s6)
    except OSError:
        pass

    return sockets


async def main() -> None:
    port = int(os.environ.get("PORT", "8088"))
    sockets = create_dual_stack_sockets(port)
    config = uvicorn.Config(app, log_level="info")
    server = uvicorn.Server(config)
    await server.serve(sockets=sockets)


if __name__ == "__main__":
    asyncio.run(main())
