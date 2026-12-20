#!/usr/bin/env python3
"""
WiFi AP + STA (single-radio same-channel concurrency) & 4G Hotspot network controller
for UFI103S_V02 (MSM8916 wcn36xx, Debian 12).
"""
import asyncio
import json
import os
import re
import time

from system_ctl import run_cmd

HOSTAPD_CONF = "/etc/ufi-manager/hostapd.conf"
DNSMASQ_CONF = "/etc/dnsmasq.d/ufi-manager.conf"


class WifiNetworkController:
    def __init__(self, db):
        self.db = db
        self._lock = asyncio.Lock()

    async def get_wifi_status(self) -> dict:
        mode = self.db.get_setting("network_mode", "ap_sta")
        ap_iface = await self._detect_ap_iface()
        sta_info = await self._get_sta_status()
        clients = await self._get_dhcp_leases()
        iw_info = await self._get_iface_channel("wlan0")
        ap_ch = await self._get_iface_channel(ap_iface) if ap_iface else None

        # Saved upstream WiFi profiles from NM
        saved = await self.list_saved_wifi()

        # Check active default route & WAN IP
        rc, route_out, _ = await run_cmd(["ip", "route", "show", "default"], timeout=5)
        wan_iface = ""
        m = re.search(r"dev\s+(\S+)", route_out)
        if m:
            wan_iface = m.group(1)

        return {
            "network_mode": mode,
            "ap_iface": ap_iface,
            "ap_ssid": self.db.get_setting("ap_ssid", "UFI-410-Manager"),
            "ap_ip": self.db.get_setting("ap_ip", "192.168.68.1"),
            "ap_channel": ap_ch or self.db.get_setting("ap_channel", 11),
            "ap_hidden": bool(self.db.get_setting("ap_hidden", False)),
            "usb_ip": self.db.get_setting("usb_ip", "192.168.69.1"),
            "sta": sta_info,
            "wlan0_channel": iw_info,
            "wan_iface": wan_iface,
            "clients": clients,
            "saved_wifi": saved,
        }

    async def _detect_ap_iface(self) -> str:
        rc, out, _ = await run_cmd(["iw", "dev"], timeout=5)
        if "type AP" in out:
            m = re.search(r"Interface\s+(\S+)[\s\S]{0,200}type AP", out)
            if m:
                return m.group(1)
        return ""

    async def _get_iface_channel(self, iface: str) -> int | None:
        if not iface:
            return None
        rc, out, _ = await run_cmd(["iw", "dev", iface, "info"], timeout=5)
        m = re.search(r"channel\s+(\d+)", out)
        return int(m.group(1)) if m else None

    async def _get_sta_status(self) -> dict:
        rc, out, _ = await run_cmd(
            ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"], timeout=6
        )
        state = "disconnected"
        conn = ""
        for line in out.splitlines():
            parts = line.split(":")
            if len(parts) >= 4 and parts[0] == "wlan0":
                state = parts[2]
                conn = parts[3]
                break
        ip_addr = ""
        rc2, out2, _ = await run_cmd(["ip", "-4", "-o", "addr", "show", "wlan0"], timeout=5)
        m = re.search(r"inet\s+([0-9.]+/\d+)", out2)
        if m:
            ip_addr = m.group(1)
        rssi = None
        rc3, out3, _ = await run_cmd(["iw", "dev", "wlan0", "link"], timeout=5)
        ms = re.search(r"signal:\s*(-?\d+)\s*dBm", out3)
        if ms:
            rssi = int(ms.group(1))
        return {
            "connected": state == "connected",
            "state": state,
            "ssid": conn,
            "ip": ip_addr,
            "rssi_dbm": rssi,
        }

    async def _get_dhcp_leases(self) -> list[dict]:
        leases = []
        for path in ("/var/lib/misc/dnsmasq.leases", "/tmp/dnsmasq.leases"):
            if not os.path.exists(path):
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        parts = line.strip().split()
                        if len(parts) >= 4:
                            leases.append(
                                {
                                    "expires": int(parts[0]) if parts[0].isdigit() else 0,
                                    "mac": parts[1],
                                    "ip": parts[2],
                                    "hostname": parts[3] if parts[3] != "*" else "未知设备",
                                }
                            )
            except Exception:
                pass
        return leases

    async def scan_wifi(self) -> tuple[bool, list[dict] | str]:
        ap_if = await self._detect_ap_iface()
        if ap_if == "wlan0":
            rc, out, _ = await run_cmd(["iw", "dev", "wlan0", "scan", "ap-force"], timeout=15)
            if rc == 0 and out.strip():
                return True, self._parse_iw_scan(out)
        await run_cmd(["nmcli", "dev", "wifi", "rescan", "ifname", "wlan0"], timeout=12)
        rc, out, err = await run_cmd(
            ["nmcli", "-t", "-e", "no", "-f", "SSID,SIGNAL,CHAN,SECURITY,IN-USE", "dev", "wifi", "list", "ifname", "wlan0"],
            timeout=12,
        )
        if rc != 0:
            return False, "当前处于热点模式，单射频硬件不支持并发扫描，请直接手动输入上级 WiFi 名称与密码后点击连接。"
        seen = {}
        for line in out.splitlines():
            parts = line.rsplit(":", 4)
            if len(parts) != 5:
                continue
            ssid, sig, chan, sec, inuse = parts
            ssid = ssid.strip()
            if not ssid:
                continue
            sig_i = int(sig) if sig.isdigit() else 0
            if ssid not in seen or sig_i > seen[ssid]["signal"]:
                seen[ssid] = {
                    "ssid": ssid,
                    "signal": sig_i,
                    "channel": int(chan) if chan.isdigit() else 0,
                    "security": sec or "OPEN",
                    "in_use": inuse.strip() == "*",
                }
        res = sorted(seen.values(), key=lambda x: (-int(x["in_use"]), -x["signal"]))
        return True, res

    def _parse_iw_scan(self, text: str) -> list[dict]:
        seen = {}
        cur = {}
        def commit():
            ssid = cur.get("ssid", "").strip()
            if not ssid:
                return
            sig = cur.get("signal", 0)
            if ssid not in seen or sig > seen[ssid]["signal"]:
                seen[ssid] = {
                    "ssid": ssid,
                    "signal": sig,
                    "channel": cur.get("channel", 0),
                    "security": cur.get("security", "OPEN"),
                    "in_use": False,
                }
        for line in text.splitlines():
            if line.startswith("BSS "):
                commit()
                cur = {"security": "OPEN", "signal": 0, "channel": 0, "ssid": ""}
            elif "SSID:" in line:
                cur["ssid"] = line.split("SSID:", 1)[1].strip()
            elif "signal:" in line:
                m = re.search(r"(-?\d+)", line)
                if m:
                    dbm = int(m.group(1))
                    cur["signal"] = max(0, min(100, 2 * (dbm + 100)))
            elif "DS Parameter set: channel" in line:
                m = re.search(r"channel\s+(\d+)", line)
                if m:
                    cur["channel"] = int(m.group(1))
            elif "RSN:" in line or "WPA:" in line:
                cur["security"] = "WPA2"
        commit()
        return sorted(seen.values(), key=lambda x: -x["signal"])

    async def list_saved_wifi(self) -> list[dict]:
        rc, out, _ = await run_cmd(
            ["nmcli", "-t", "-f", "NAME,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY", "connection", "show"],
            timeout=8,
        )
        items = []
        for line in out.splitlines():
            parts = line.rsplit(":", 3)
            if len(parts) == 4 and parts[1] == "802-11-wireless":
                if parts[0].startswith("ufi-ap"):
                    continue
                items.append(
                    {
                        "name": parts[0],
                        "autoconnect": parts[2] == "yes",
                        "priority": int(parts[3]) if parts[3].lstrip("-").isdigit() else 0,
                    }
                )
        return items

    async def connect_upstream_wifi(self, ssid: str, password: str = "") -> tuple[bool, str]:
        ssid = (ssid or "").strip()
        if not ssid:
            return False, "SSID 不能为空"
        self.db.set_setting("network_mode", "ap_sta")
        # Switch wlan0 out of AP mode into managed STA cleanly without calling `iw set type` on running wcn36xx
        await run_cmd(["pkill", "-TERM", "-f", "hostapd.*/etc/ufi-manager/hostapd.conf"], timeout=5)
        await asyncio.sleep(1.5)
        await run_cmd(["ip", "addr", "flush", "dev", "wlan0"], timeout=5)
        await run_cmd(["nmcli", "dev", "set", "wlan0", "managed", "yes"], timeout=5)
        await asyncio.sleep(1.5)
        await run_cmd(["nmcli", "connection", "delete", ssid], timeout=8)
        # Create explicit NM WiFi profile (autoconnect=no first to avoid race with nmcli up)
        cmd = [
            "nmcli", "connection", "add", "type", "wifi", "ifname", "wlan0",
            "con-name", ssid, "ssid", ssid, "connection.autoconnect", "no",
        ]
        if password:
            cmd += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password]
        rc, out, err = await run_cmd(cmd, timeout=15)
        if rc != 0:
            await self.apply_network_topology()
            return False, f"保存 WiFi 配置失败: {err or out}"
        rc2, out2, err2 = await run_cmd(["nmcli", "connection", "up", ssid], timeout=30)
        if rc2 != 0:
            # Auto-fallback back to AP so user is NEVER locked out!
            await self.apply_network_topology()
            return False, f"连接 [{ssid}] 失败（已自动恢复本地管理热点防失联）: {err2 or out2}"
        await run_cmd(["nmcli", "connection", "modify", ssid, "connection.autoconnect", "yes"], timeout=8)
        ok_ap, msg_ap = await self.apply_network_topology()
        return True, f"已连接上级 WiFi [{ssid}]！{msg_ap}（可通过同一局域网访问 http://ufi.local 或 USB 192.168.69.1）"

    async def forget_upstream_wifi(self, name: str) -> tuple[bool, str]:
        rc, out, err = await run_cmd(["nmcli", "connection", "delete", name], timeout=10)
        return rc == 0, (out or err).strip()

    async def update_ap_settings(
        self, ssid: str, password: str, channel: int, hidden: bool, network_mode: str
    ) -> tuple[bool, str]:
        ssid = (ssid or "").strip()
        if not ssid or len(ssid) > 32:
            return False, "热点名称长度需在 1-32 字节之间"
        if password and len(password) < 8:
            return False, "WPA2 密码长度至少 8 位（或留空为开放网络）"
        ch = max(1, min(11, int(channel or 11)))
        if network_mode not in ("ap_sta", "ap_4g"):
            return False, "无效的网络模式"
        self.db.set_settings(
            {
                "ap_ssid": ssid,
                "ap_password": password,
                "ap_channel": ch,
                "ap_hidden": bool(hidden),
                "network_mode": network_mode,
            }
        )
        return await self.apply_network_topology()

    async def apply_network_topology(self) -> tuple[bool, str]:
        """
        Applies AP + STA (same-channel virtual AP uap0 + wlan0 STA) or AP-only 4G hotspot,
        configures hostapd, dnsmasq, and iptables NAT cleanly.
        """
        async with self._lock:
            script = "/usr/local/sbin/ufi-net-apply.sh"
            if os.path.exists(script):
                mode = self.db.get_setting("network_mode", "ap_sta")
                ssid = self.db.get_setting("ap_ssid", "UFI-410-Manager")
                pwd = self.db.get_setting("ap_password", "ufi12345678")
                ch = str(self.db.get_setting("ap_channel", 11))
                hid = "1" if self.db.get_setting("ap_hidden", False) else "0"
                ap_ip = self.db.get_setting("ap_ip", "192.168.68.1")
                usb_ip = self.db.get_setting("usb_ip", "192.168.69.1")
                rc, out, err = await run_cmd(
                    [script, mode, ssid, pwd, ch, hid, ap_ip, usb_ip], timeout=40
                )
                if rc == 0:
                    return True, out.strip() or "网络拓扑已生效"
                return False, (err or out).strip()
            return False, "缺少底层网络脚本 /usr/local/sbin/ufi-net-apply.sh"
