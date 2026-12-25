#!/usr/bin/env python3
"""
AdGuard Home DNS, Anti-Pollution (DoH/DoT), Ad-Block & Local Domain Rewrite Controller
for UFI103S_V02 (MSM8916 Debian 12, 500MB RAM / eMMC-safe).

Design notes:
  - QueryLog stays strictly RAM-only (file_enabled: false, size_memory: 500) to avoid eMMC wear.
  - Coexists cleanly with dnsmasq: when AdGuard Home is active (/etc/ufi-manager/adguard-active),
    dnsmasq runs with port=0 (DHCP-only for usb0/AP) and AdGuard Home owns port 53 everywhere.
  - Uses China-reachable encrypted DoH/DoT upstreams (AliDNS + DNSPod) by default to defeat ISP
    DNS hijacking/pollution while keeping domestic CDN speed optimal.
  - Filter updates try direct fetch first (China-friendly anti-AD + jsDelivr mirrors), and can
    automatically fall back to a live cleaned proxy node when GFW blocks an upstream rule URL.
"""
import asyncio
import hashlib
import os
import re
import socket
import struct
import time
from pathlib import Path

import aiohttp
import yaml

from system_ctl import run_cmd

AGH_BIN = "/opt/AdGuardHome/AdGuardHome"
AGH_CONF = "/etc/ufi-manager/AdGuardHome.yaml"
AGH_WORKDIR = "/var/lib/ufi-manager/agh"
AGH_MIRROR_DIR = "/var/lib/ufi-manager/agh/mirror_filters"
AGH_FLAG = "/etc/ufi-manager/adguard-active"
AGH_API = "http://127.0.0.1:3000"

DEFAULT_UPSTREAMS = [
    "https://dns.alidns.com/dns-query",
    "https://doh.pub/dns-query",
    "tls://dns.alidns.com",
    "tls://dot.pub",
]
DEFAULT_BOOTSTRAP = ["223.5.5.5", "119.29.29.29", "114.114.114.114"]
DEFAULT_FALLBACK = ["223.5.5.5", "119.29.29.29"]

PRESET_FILTERS = [
    {
        "id": 1,
        "enabled": True,
        "url": "https://anti-ad.net/adguard.txt",
        "name": "anti-AD（中文主力去广告，国内直连）",
    },
    {
        "id": 2,
        "enabled": False,
        "url": "https://gcore.jsdelivr.net/gh/Cats-Team/AdRules@main/dns.txt",
        "name": "AdRules DNS（Cats-Team CDN 镜像，约22万条）",
    },
    {
        "id": 3,
        "enabled": False,
        "url": "https://gcore.jsdelivr.net/gh/AdguardTeam/FiltersRegistry@master/filters/filter_15_DnsFilter/filter.txt",
        "name": "AdGuard DNS Filter（官方基础英文规则）",
    },
]


def _get_primary_lan_ip() -> str:
    """Return current wlan0 IPv4 (home WiFi STA IP or AP 192.168.68.1), fallback 192.168.68.1."""
    try:
        import subprocess
        out = subprocess.check_output(["ip", "-4", "-o", "addr", "show", "wlan0"], text=True, timeout=3)
        m = re.search(r"inet\s+([\d.]+)/", out)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "192.168.68.1"


def _get_primary_lan_ipv6() -> str:
    """Return first non-link-local IPv6 on wlan0 if present."""
    try:
        import subprocess
        out = subprocess.check_output(["ip", "-6", "-o", "addr", "show", "dev", "wlan0", "scope", "global"], text=True, timeout=3)
        m = re.search(r"inet6\s+([0-9a-fA-F:]+)/", out)
        if m:
            return m.group(1)
    except Exception:
        pass
    return ""


def _get_all_wlan_ipv6() -> set[str]:
    """Return all IPv6 addresses on wlan0 (global + link-local) without prefix length."""
    addrs: set[str] = set()
    try:
        import subprocess
        out = subprocess.check_output(["ip", "-6", "-o", "addr", "show", "dev", "wlan0"], text=True, timeout=3)
        for m in re.finditer(r"inet6\s+([0-9a-fA-F:]+)/", out):
            addrs.add(m.group(1))
    except Exception:
        pass
    return addrs


def _read_resolv_nameservers() -> list[str]:
    try:
        txt = Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="ignore")
        return [l.split()[1].strip() for l in txt.splitlines() if l.strip().startswith("nameserver ") and len(l.split()) >= 2]
    except Exception:
        return []


def _extract_lan_clients(stats: dict | None, qlog: dict | None, self_ips: set[str]) -> list[str]:
    """Extract unique external LAN client IPs seen in AGH stats/querylog (exclude loopback & self probe IPs)."""
    seen: list[str] = []
    skip = {"127.0.0.1", "::1", "localhost", ""} | self_ips

    def _add(ip: str):
        ip = str(ip or "").strip()
        if not ip or ip in skip or ip.startswith("127."):
            return
        if ip not in seen:
            seen.append(ip)

    if isinstance(stats, dict):
        for entry in (stats.get("top_clients") or []):
            if isinstance(entry, dict):
                for k in entry.keys():
                    _add(k)
    if isinstance(qlog, dict):
        for item in (qlog.get("data") or []):
            if isinstance(item, dict):
                _add(item.get("client", ""))
    return seen


def _read_agh_rss_mb() -> tuple[int | None, float]:
    """Read AdGuardHome PID and RSS memory (MB) from /proc."""
    try:
        for ent in os.listdir("/proc"):
            if not ent.isdigit():
                continue
            try:
                comm = Path(f"/proc/{ent}/comm").read_text(errors="ignore").strip()
                if comm == "AdGuardHome":
                    status = Path(f"/proc/{ent}/status").read_text(errors="ignore")
                    m = re.search(r"VmRSS:\s*(\d+)\s*kB", status)
                    rss = round(int(m.group(1)) / 1024.0, 1) if m else 0.0
                    return int(ent), rss
            except Exception:
                continue
    except Exception:
        pass
    return None, 0.0


def _build_default_yaml(lan_ip: str) -> dict:
    return {
        "http": {
            "pprof": {"port": 6060, "enabled": False},
            "address": "0.0.0.0:3000",
            "session_ttl": "720h",
        },
        "users": [],
        "auth_attempts": 5,
        "block_auth_min": 15,
        "http_proxy": "",
        "language": "zh-cn",
        "theme": "auto",
        "dns": {
            "bind_hosts": ["0.0.0.0"],
            "port": 53,
            "anonymize_client_ip": False,
            "ratelimit": 0,
            "ratelimit_subnet_len_ipv4": 24,
            "ratelimit_subnet_len_ipv6": 56,
            "refuse_any": True,
            "upstream_dns": list(DEFAULT_UPSTREAMS),
            "upstream_dns_file": "",
            "bootstrap_dns": list(DEFAULT_BOOTSTRAP),
            "fallback_dns": list(DEFAULT_FALLBACK),
            "upstream_mode": "parallel",
            "fastest_timeout": "1s",
            "allowed_clients": [],
            "disallowed_clients": [],
            "blocked_hosts": ["version.bind", "id.server", "hostname.bind"],
            "trusted_proxies": ["127.0.0.0/8", "::1/128"],
            "cache_enabled": True,
            "cache_size": 4194304,
            "cache_ttl_min": 60,
            "cache_ttl_max": 86400,
            "cache_optimistic": True,
            "bogus_nxdomain": [],
            "aaaa_disabled": False,
            "enable_dnssec": False,
            "edns_client_subnet": {"custom_ip": "", "enabled": False, "use_custom": False},
            "max_goroutines": 120,
            "handle_ddr": True,
            "ipset": [],
            "bootstrap_prefer_ipv6": False,
            "upstream_timeout": "6s",
            "private_networks": [],
            "use_private_ptr_resolvers": False,
            "local_ptr_upstreams": [],
            "use_dns64": False,
            "serve_http3": False,
            "use_http3_upstreams": False,
            "serve_plain_dns": True,
        },
        "tls": {"enabled": False},
        "querylog": {
            "dir_path": "",
            "ignored": [],
            "interval": "24h",
            "size_memory": 500,
            "enabled": True,
            "file_enabled": False,
        },
        "statistics": {
            "dir_path": "",
            "ignored": [],
            "enabled": True,
            "interval": "24h",
        },
        "filters": [dict(f) for f in PRESET_FILTERS],
        "whitelist_filters": [],
        "user_rules": [],
        "dhcp": {"enabled": False},
        "filtering": {
            "blocking_ipv4": "",
            "blocking_ipv6": "",
            "blocked_services": {"schedule": {"time_zone": "Asia/Shanghai"}, "ids": []},
            "protection_disabled_until": None,
            "safe_search": {"enabled": False},
            "blocking_mode": "default",
            "parental_block_host": "family-block.dns.adguard.com",
            "safebrowsing_block_host": "standard-block.dns.adguard.com",
            "rewrites": [
                {"domain": "ufi.local", "answer": lan_ip, "enabled": True},
                {"domain": "ufi.lan", "answer": lan_ip, "enabled": True},
                {"domain": "ufi.home", "answer": lan_ip, "enabled": True},
            ],
            "safebrowsing_cache_size": 1048576,
            "safesearch_cache_size": 1048576,
            "parental_cache_size": 1048576,
            "cache_time": 30,
            "filters_update_interval": 24,
            "blocked_response_ttl": 10,
            "filtering_enabled": True,
            "parental_enabled": False,
            "safebrowsing_enabled": False,
            "protection_enabled": True,
        },
        "clients": {"runtime_sources": {"whois": False, "arp": True, "rdns": False, "dhcp": False, "hosts": True}, "persistent": []},
        "log": {"enabled": True, "file": "", "max_backups": 0, "max_size": 10, "max_age": 1, "compress": False, "local_time": True, "verbose": False},
        "os": {"group": "", "user": "", "rlimit_nofile": 0},
        "schema_version": 29,
    }


def _udp_dns_probe(domain: str, server: str = "127.0.0.1", port: int = 53, timeout: float = 3.5) -> dict:
    """Send a minimal A-record UDP DNS query and parse answer IPv4s + latency."""
    domain = domain.strip().strip(".")
    labels = [p.encode("ascii") for p in domain.split(".") if p]
    qname = b"".join(bytes([len(l)]) + l for l in labels) + b"\x00"
    txid = os.urandom(2)
    header = txid + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
    packet = header + qname + b"\x00\x01\x00\x01"  # QTYPE=A, QCLASS=IN
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    t0 = time.monotonic()
    try:
        s.sendto(packet, (server, port))
        resp, _ = s.recvfrom(1024)
        ms = round((time.monotonic() - t0) * 1000.0, 1)
    finally:
        s.close()

    if len(resp) < 12:
        return {"ok": False, "domain": domain, "error": "DNS 响应过短"}
    rcode = resp[3] & 0x0F
    ancount = struct.unpack("!H", resp[6:8])[0]
    # Skip question
    off = 12
    while off < len(resp) and resp[off] != 0:
        if (resp[off] & 0xC0) == 0xC0:
            off += 2
            break
        off += resp[off] + 1
    else:
        off += 1
    off += 4

    ips = []
    for _ in range(ancount):
        if off >= len(resp):
            break
        if (resp[off] & 0xC0) == 0xC0:
            off += 2
        else:
            while off < len(resp) and resp[off] != 0:
                off += resp[off] + 1
            off += 1
        if off + 10 > len(resp):
            break
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", resp[off : off + 10])
        off += 10
        rdata = resp[off : off + rdlen]
        off += rdlen
        if rtype == 1 and len(rdata) == 4:
            ips.append(socket.inet_ntoa(rdata))

    blocked = (rcode == 3) or ("0.0.0.0" in ips) or (rcode == 0 and len(ips) == 0)
    return {
        "ok": True,
        "domain": domain,
        "rcode": rcode,
        "ips": ips,
        "blocked": blocked,
        "latency_ms": ms,
    }


class DnsController:
    def __init__(self, db):
        self.db = db
        self._mirror_map: dict[str, str] = {}  # id -> original_url

    def ensure_config(self) -> bool:
        os.makedirs(os.path.dirname(AGH_CONF), exist_ok=True)
        os.makedirs(AGH_WORKDIR, exist_ok=True)
        os.makedirs(AGH_MIRROR_DIR, exist_ok=True)
        if not os.path.exists(AGH_CONF):
            cfg = _build_default_yaml(_get_primary_lan_ip())
            with open(AGH_CONF, "w", encoding="utf-8") as f:
                yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
            return True
        return False

    async def _api(self, method: str, path: str, json_body=None, timeout: float = 12.0):
        url = f"{AGH_API}{path}"
        to = aiohttp.ClientTimeout(total=timeout)
        async with aiohttp.ClientSession(timeout=to) as sess:
            async with sess.request(method, url, json=json_body) as r:
                txt = await r.text()
                if r.status >= 400:
                    raise RuntimeError(f"AdGuard API {r.status}: {txt[:200]}")
                if not txt.strip():
                    return {}
                try:
                    return await r.json(content_type=None)
                except Exception:
                    return {"raw": txt}

    async def _sync_dnsmasq_port(self, agh_enabled: bool):
        conf = "/etc/dnsmasq.d/ufi-manager.conf"
        if agh_enabled:
            Path(AGH_FLAG).write_text("1\n", encoding="utf-8")
        else:
            try:
                os.remove(AGH_FLAG)
            except FileNotFoundError:
                pass
        if os.path.exists(conf):
            lines = Path(conf).read_text(encoding="utf-8", errors="ignore").splitlines()
            lines = [l for l in lines if l.strip() != "port=0"]
            if agh_enabled:
                lines.insert(0, "port=0")
            Path(conf).write_text("\n".join(lines) + "\n", encoding="utf-8")
        await run_cmd(["systemctl", "restart", "dnsmasq"], timeout=10)

    async def _sync_host_dns(self, agh_enabled: bool):
        """Point the stick's active upstream NM WiFi connection at local AdGuard Home (with public fallback)."""
        rc, out, _ = await run_cmd(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"], timeout=6)
        if rc != 0 or not out.strip():
            return
        conn_name = ""
        for line in out.splitlines():
            parts = line.split(":")
            if len(parts) >= 3 and parts[1] == "802-11-wireless" and parts[2] == "wlan0":
                conn_name = parts[0]
                break
        if not conn_name:
            return
        rc2, cur_out, _ = await run_cmd(
            ["nmcli", "-t", "-f", "ipv4.dns,ipv4.ignore-auto-dns,ipv6.ignore-auto-dns", "connection", "show", conn_name],
            timeout=6,
        )
        cur_txt = cur_out if rc2 == 0 else ""
        if agh_enabled:
            want_dns = "127.0.0.1 223.5.5.5"
            if ("127.0.0.1" in cur_txt) and ("ipv4.ignore-auto-dns:yes" in cur_txt) and ("ipv6.ignore-auto-dns:yes" in cur_txt):
                return
            rc3, _, _ = await run_cmd(
                [
                    "nmcli", "connection", "modify", conn_name,
                    "ipv4.dns", want_dns,
                    "ipv4.ignore-auto-dns", "yes",
                    "ipv6.ignore-auto-dns", "yes",
                ],
                timeout=8,
            )
            if rc3 == 0:
                await run_cmd(["nmcli", "device", "reapply", "wlan0"], timeout=10)
        else:
            if ("ipv4.ignore-auto-dns:no" in cur_txt) and ("ipv6.ignore-auto-dns:no" in cur_txt) and ("127.0.0.1" not in cur_txt):
                return
            rc3, _, _ = await run_cmd(
                [
                    "nmcli", "connection", "modify", conn_name,
                    "ipv4.dns", "",
                    "ipv4.ignore-auto-dns", "no",
                    "ipv6.ignore-auto-dns", "no",
                ],
                timeout=8,
            )
            if rc3 == 0:
                await run_cmd(["nmcli", "device", "reapply", "wlan0"], timeout=10)

    async def enable_service(self, enabled: bool) -> tuple[bool, str]:
        if not os.path.exists(AGH_BIN):
            return False, "AdGuard Home 二进制文件未安装 (/opt/AdGuardHome/AdGuardHome)"
        if enabled:
            self.ensure_config()
            await self._sync_dnsmasq_port(True)
            await run_cmd(["systemctl", "enable", "adguardhome"], timeout=10)
            rc, _, err = await run_cmd(["systemctl", "restart", "adguardhome"], timeout=15)
            if rc != 0:
                await self._sync_dnsmasq_port(False)
                return False, f"AdGuard Home 启动失败: {err.strip()}"
            # Wait up to 6s for HTTP API to come online
            for _ in range(12):
                try:
                    await self._api("GET", "/control/status", timeout=2.0)
                    break
                except Exception:
                    await asyncio.sleep(0.5)
            await self._sync_host_dns(True)
            self.db.set_setting("adguard_enabled", True)
            self.db.log_event("info", "dns", "已开启 AdGuard Home 全屋去广告 & 防污染 DNS (Port 53)")
            return True, "AdGuard Home 已开启并接管 53 端口"
        else:
            await self._sync_host_dns(False)
            await run_cmd(["systemctl", "stop", "adguardhome"], timeout=10)
            await run_cmd(["systemctl", "disable", "adguardhome"], timeout=10)
            await self._sync_dnsmasq_port(False)
            self.db.set_setting("adguard_enabled", False)
            self.db.log_event("info", "dns", "已停止 AdGuard Home，已恢复 dnsmasq 默认解析")
            return True, "AdGuard Home 已停止，已恢复默认 dnsmasq 解析"

    async def get_status(self) -> dict:
        installed = os.path.exists(AGH_BIN)
        lan_ip = _get_primary_lan_ip()
        lan_ipv6 = _get_primary_lan_ipv6()
        host_ns = _read_resolv_nameservers()
        host_dns_self = bool(host_ns and host_ns[0] == "127.0.0.1")
        pid, rss_mb = _read_agh_rss_mb()
        running = pid is not None
        res = {
            "installed": installed,
            "running": running,
            "pid": pid,
            "rss_mb": rss_mb,
            "lan_ip": lan_ip,
            "lan_ipv6": lan_ipv6,
            "host_dns_self": host_dns_self,
            "host_nameservers": host_ns,
            "lan_clients": [],
            "lan_clients_count": 0,
            "agh_web_url": f"http://{lan_ip}:3000",
            "protection_enabled": False,
            "version": "",
            "stats": {"queries": 0, "blocked": 0, "blocked_pct": 0.0, "avg_ms": 0.0},
            "dns_config": {
                "upstream_dns": DEFAULT_UPSTREAMS,
                "bootstrap_dns": DEFAULT_BOOTSTRAP,
                "fallback_dns": DEFAULT_FALLBACK,
                "upstream_mode": "parallel",
                "dnssec_enabled": False,
                "cache_size": 4194304,
            },
            "filters": [],
            "total_rules": 0,
            "user_rules": [],
            "rewrites": [],
            "recent_logs": [],
            "presets": PRESET_FILTERS,
        }
        if not running:
            return res

        try:
            st, stats, dcfg, flt, rws, qlog = await asyncio.gather(
                self._api("GET", "/control/status"),
                self._api("GET", "/control/stats"),
                self._api("GET", "/control/dns_info"),
                self._api("GET", "/control/filtering/status"),
                self._api("GET", "/control/rewrite/list"),
                self._api("GET", "/control/querylog?limit=25"),
                return_exceptions=True,
            )
            if isinstance(st, dict):
                res["protection_enabled"] = bool(st.get("protection_enabled", False))
                res["version"] = st.get("version", "")
            if isinstance(stats, dict):
                q = int(stats.get("num_dns_queries", 0) or 0)
                b = int(stats.get("num_blocked_filtering", 0) or 0)
                avg_s = float(stats.get("avg_processing_time", 0) or 0)
                res["stats"] = {
                    "queries": q,
                    "blocked": b,
                    "blocked_pct": round((b * 100.0 / q), 1) if q > 0 else 0.0,
                    "avg_ms": round(avg_s * 1000.0, 2),
                }
            if isinstance(dcfg, dict):
                res["dns_config"] = {
                    "upstream_dns": dcfg.get("upstream_dns") or [],
                    "bootstrap_dns": dcfg.get("bootstrap_dns") or [],
                    "fallback_dns": dcfg.get("fallback_dns") or [],
                    "upstream_mode": dcfg.get("upstream_mode") or "parallel",
                    "dnssec_enabled": bool(dcfg.get("dnssec_enabled", False)),
                    "cache_size": int(dcfg.get("cache_size", 4194304) or 0),
                }
            if isinstance(flt, dict):
                flist = flt.get("filters") or []
                res["filters"] = flist
                res["total_rules"] = sum(int(x.get("rules_count", 0) or 0) for x in flist if x.get("enabled"))
                res["user_rules"] = flt.get("user_rules") or []
                res["filtering_enabled"] = bool(flt.get("enabled", True))
                res["filters_interval_h"] = int(flt.get("interval", 24) or 24)
            if isinstance(rws, list):
                res["rewrites"] = rws
            if isinstance(qlog, dict):
                logs = []
                for item in (qlog.get("data") or [])[:25]:
                    qinfo = item.get("question") or {}
                    reason = item.get("reason", "")
                    logs.append({
                        "time": item.get("time", ""),
                        "domain": qinfo.get("name", ""),
                        "qtype": qinfo.get("type", ""),
                        "client": item.get("client", ""),
                        "blocked": reason.startswith("Filtered"),
                        "reason": reason,
                        "elapsed_ms": round(float(item.get("elapsedMs", 0) or 0), 1),
                        "upstream": item.get("upstream", ""),
                    })
                res["recent_logs"] = logs
            self_ips = {"192.168.69.1", lan_ip} | _get_all_wlan_ipv6()
            if lan_ipv6:
                self_ips.add(lan_ipv6)
            lan_clients = _extract_lan_clients(stats if isinstance(stats, dict) else None, qlog if isinstance(qlog, dict) else None, self_ips)
            res["lan_clients"] = lan_clients
            res["lan_clients_count"] = len(lan_clients)
        except Exception as e:
            res["api_error"] = str(e)
        return res

    async def set_protection(self, enabled: bool) -> tuple[bool, str]:
        try:
            await self._api("POST", "/control/dns_config", {"protection_enabled": bool(enabled)})
            return True, "DNS 过滤保护已开启" if enabled else "DNS 过滤保护已暂停（仍保留解析）"
        except Exception as e:
            return False, str(e)

    async def save_upstream(self, payload: dict) -> tuple[bool, str]:
        def _split_lines(v):
            if isinstance(v, list):
                return [str(x).strip() for x in v if str(x).strip()]
            return [x.strip() for x in str(v or "").splitlines() if x.strip()]

        up = _split_lines(payload.get("upstream_dns"))
        bs = _split_lines(payload.get("bootstrap_dns")) or list(DEFAULT_BOOTSTRAP)
        fb = _split_lines(payload.get("fallback_dns")) or list(DEFAULT_FALLBACK)
        if not up:
            return False, "上游 DNS 不能为空"
        mode = str(payload.get("upstream_mode", "parallel"))
        if mode not in ("", "load_balance", "parallel", "fastest_addr"):
            mode = "parallel"
        body = {
            "upstream_dns": up,
            "bootstrap_dns": bs,
            "fallback_dns": fb,
            "upstream_mode": mode,
            "dnssec_enabled": bool(payload.get("dnssec_enabled", False)),
            "cache_size": max(524288, min(16777216, int(payload.get("cache_size", 4194304) or 4194304))),
        }
        try:
            await self._api("POST", "/control/dns_config", body)
            self.db.log_event("info", "dns", f"已更新防污染上游 DNS（{len(up)} 条，模式 {mode}）")
            return True, "上游防污染 DNS 配置已生效"
        except Exception as e:
            return False, str(e)

    async def manage_filter(self, action: str, name: str = "", url: str = "", enabled: bool = True) -> tuple[bool, str]:
        url = url.strip()
        name = name.strip() or url
        try:
            if action == "add":
                if not url:
                    return False, "规则订阅链接不能为空"
                await self._api("POST", "/control/filtering/add_url", {"name": name, "url": url, "whitelist": False}, timeout=35)
                self.db.log_event("info", "dns", f"已添加去广告规则: {name}")
                return True, f"规则「{name}」已添加并加载"
            elif action == "toggle":
                await self._api(
                    "POST",
                    "/control/filtering/set_url",
                    {"url": url, "whitelist": False, "data": {"name": name, "url": url, "enabled": bool(enabled)}},
                    timeout=35,
                )
                return True, f"规则「{name}」已{'启用' if enabled else '停用'}"
            elif action == "delete":
                await self._api("POST", "/control/filtering/remove_url", {"url": url, "whitelist": False}, timeout=15)
                return True, f"已删除规则「{name}」"
            return False, f"未知操作: {action}"
        except Exception as e:
            return False, str(e)

    async def refresh_filters(self, proxy_url: str | None = None, proxy_provider=None) -> tuple[bool, str]:
        """Refresh enabled AdGuard filter lists; if direct fetch fails (GFW), auto-fallback via proxy mirror."""
        try:
            resp = await self._api("POST", "/control/filtering/refresh", {"whitelist": False}, timeout=45)
            updated = int(resp.get("updated", 0) or 0) if isinstance(resp, dict) else 0
            flt = await self._api("GET", "/control/filtering/status")
            broken = [
                f for f in (flt.get("filters") or [])
                if f.get("enabled") and int(f.get("rules_count", 0) or 0) == 0 and str(f.get("url", "")).startswith("http")
                and "127.0.0.1/api/dns/mirror/" not in str(f.get("url", ""))
            ]
            mirrored = 0
            if broken and proxy_provider is not None:
                # Try proxy mirror fetch for any GFW-blocked filter
                os.makedirs(AGH_MIRROR_DIR, exist_ok=True)
                async with proxy_provider() as p_url:
                    if p_url:
                        to = aiohttp.ClientTimeout(total=30)
                        async with aiohttp.ClientSession(timeout=to) as sess:
                            for f in broken:
                                orig_url = f["url"]
                                fid = hashlib.sha1(orig_url.encode()).hexdigest()[:12]
                                try:
                                    async with sess.get(orig_url, proxy=p_url, headers={"User-Agent": "AdGuardHome"}) as r:
                                        if r.status == 200:
                                            txt = await r.text(errors="ignore")
                                            if len(txt) > 500:
                                                Path(AGH_MIRROR_DIR, f"{fid}.txt").write_text(txt, encoding="utf-8")
                                                local_url = f"http://127.0.0.1/api/dns/mirror/{fid}.txt"
                                                await self._api(
                                                    "POST",
                                                    "/control/filtering/set_url",
                                                    {"url": orig_url, "whitelist": False, "data": {"name": f["name"], "url": local_url, "enabled": True}},
                                                    timeout=25,
                                                )
                                                mirrored += 1
                                except Exception:
                                    continue
            flt2 = await self._api("GET", "/control/filtering/status")
            total = sum(int(x.get("rules_count", 0) or 0) for x in (flt2.get("filters") or []) if x.get("enabled"))
            extra = f"（其中 {mirrored} 条通过清洗代理兜底镜像）" if mirrored else ""
            msg = f"规则刷新完成：共 {total:,} 条生效（本次更新 {updated} 组）{extra}"
            self.db.log_event("info", "dns", msg)
            return True, msg
        except Exception as e:
            return False, f"规则更新失败: {e}"

    async def manage_rewrite(self, action: str, domain: str, answer: str) -> tuple[bool, str]:
        domain = domain.strip().lower()
        answer = answer.strip()
        if not domain or not answer:
            return False, "域名与解析目标 IP 均不能为空"
        try:
            if action == "add":
                await self._api("POST", "/control/rewrite/add", {"domain": domain, "answer": answer})
                self.db.log_event("info", "dns", f"添加本地域名解析: {domain} -> {answer}")
                return True, f"已添加 {domain} → {answer}"
            elif action == "delete":
                await self._api("POST", "/control/rewrite/delete", {"domain": domain, "answer": answer})
                return True, f"已删除 {domain} → {answer}"
            return False, f"未知操作: {action}"
        except Exception as e:
            return False, str(e)

    async def save_user_rules(self, rules_text: str) -> tuple[bool, str]:
        rules = [line.strip() for line in str(rules_text or "").splitlines() if line.strip()]
        try:
            await self._api("POST", "/control/filtering/set_rules", {"rules": rules})
            return True, f"已保存 {len(rules)} 条自定义放行/拦截规则"
        except Exception as e:
            return False, str(e)

    async def sync_self_rewrites(self):
        """Keep ufi.local/ufi.lan/ufi.home pointing to the stick's active wlan0 IP and host DNS pointing at AGH."""
        pid, _ = _read_agh_rss_mb()
        if pid is None:
            return
        await self._sync_host_dns(True)
        lan_ip = _get_primary_lan_ip()
        try:
            rws = await self._api("GET", "/control/rewrite/list")
            if not isinstance(rws, list):
                return
            for dom in ("ufi.local", "ufi.lan", "ufi.home"):
                existing = [r for r in rws if r.get("domain") == dom]
                if any(r.get("answer") == lan_ip for r in existing):
                    continue
                for old in existing:
                    await self._api("POST", "/control/rewrite/delete", {"domain": dom, "answer": old.get("answer", "")})
                await self._api("POST", "/control/rewrite/add", {"domain": dom, "answer": lan_ip})
        except Exception:
            pass

    async def test_query(self, domain: str) -> dict:
        domain = (domain or "ad.doubleclick.net").strip()
        if not re.match(r"^[a-zA-Z0-9._-]{1,253}$", domain):
            return {"ok": False, "error": "域名格式非法"}
        return await asyncio.to_thread(_udp_dns_probe, domain, "127.0.0.1", 53, 4.0)
