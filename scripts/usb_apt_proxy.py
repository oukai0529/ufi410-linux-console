#!/usr/bin/env python3
"""
Minimal temporary HTTP/HTTPS (CONNECT) forward proxy for provisioning Debian 12 over USB RNDIS.
Allows `apt-get` and `git clone` on the stick (192.168.69.1) to use the Windows host's internet
via 192.168.69.x:18080 without needing WiFi credentials or Windows ICS.
"""
import asyncio
import socket
import sys


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    try:
        header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15)
    except Exception:
        writer.close()
        return

    lines = header.decode("latin1").split("\r\n")
    if not lines:
        writer.close()
        return
    parts = lines[0].split(" ")
    if len(parts) < 3:
        writer.close()
        return
    method, target, version = parts[0], parts[1], parts[2]

    try:
        if method.upper() == "CONNECT":
            host, port_s = target.rsplit(":", 1)
            port = int(port_s)
            r_rem, w_rem = await asyncio.wait_for(
                asyncio.open_connection(host, port, family=socket.AF_INET), timeout=15
            )
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            await asyncio.gather(pipe(reader, w_rem), pipe(r_rem, writer))
        else:
            # Plain HTTP proxy request: http://host[:port]/path
            if target.startswith("http://"):
                rest = target[7:]
                slash = rest.find("/")
                hostport = rest if slash == -1 else rest[:slash]
                path = "/" if slash == -1 else rest[slash:]
            else:
                writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                await writer.drain()
                writer.close()
                return
            if ":" in hostport:
                host, port_s = hostport.rsplit(":", 1)
                port = int(port_s)
            else:
                host, port = hostport, 80
            r_rem, w_rem = await asyncio.wait_for(
                asyncio.open_connection(host, port, family=socket.AF_INET), timeout=15
            )
            # Rewrite request line to origin-form path and force Connection: close (avoids pipelining stall)
            out_lines = [f"{method} {path} HTTP/1.1"]
            for ln in lines[1:]:
                low = ln.lower()
                if low.startswith("proxy-connection:") or low.startswith("connection:"):
                    continue
                if ln == "":
                    continue
                out_lines.append(ln)
            out_lines.append("Connection: close")
            out_lines.append("")
            out_lines.append("")
            w_rem.write(("\r\n".join(out_lines)).encode("latin1"))
            await w_rem.drain()
            await pipe(r_rem, writer)
    except Exception as e:
        try:
            writer.write(f"HTTP/1.1 502 Bad Gateway\r\nContent-Length: {len(str(e))}\r\n\r\n{e}".encode())
            await writer.drain()
        except Exception:
            pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18080
    srv = await asyncio.start_server(handle_client, "0.0.0.0", port)
    print(f"[PROXY] Listening on 0.0.0.0:{port}", flush=True)
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
