#!/usr/bin/env python3
"""
Fast single-stream tar-over-SSH deployer for ufi-manager -> root@192.168.69.1.
Normalizes LF line endings automatically for all scripts and Python/web files.
"""
import hashlib
import io
import os
import subprocess
import sys
import tarfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = os.path.join(BASE, "build", "keys", "ufi_ed25519")
HOST = "root@192.168.69.1"
SRC = os.path.join(BASE, "ufi-manager")


def build_tar_bytes() -> bytes:
    buf = io.BytesIO()
    files = [
        ("db.py", "opt/ufi-manager/db.py", 0o644),
        ("forwarder.py", "opt/ufi-manager/forwarder.py", 0o644),
        ("system_ctl.py", "opt/ufi-manager/system_ctl.py", 0o644),
        ("modem_ctl.py", "opt/ufi-manager/modem_ctl.py", 0o644),
        ("sim_slot.py", "opt/ufi-manager/sim_slot.py", 0o644),
        ("wifi_ctl.py", "opt/ufi-manager/wifi_ctl.py", 0o644),
        ("dns_ctl.py", "opt/ufi-manager/dns_ctl.py", 0o644),
        ("sub_cleaner.py", "opt/ufi-manager/sub_cleaner.py", 0o644),
        ("checkin_ctl.py", "opt/ufi-manager/checkin_ctl.py", 0o644),
        ("agent_ctl.py", "opt/ufi-manager/agent_ctl.py", 0o644),
        ("market_ctl.py", "opt/ufi-manager/market_ctl.py", 0o644),
        ("news_ctl.py", "opt/ufi-manager/news_ctl.py", 0o644),
        ("app.py", "opt/ufi-manager/app.py", 0o755),
        (os.path.join("static", "index.html"), "opt/ufi-manager/static/index.html", 0o644),
        (os.path.join("static", "style.css"), "opt/ufi-manager/static/style.css", 0o644),
        (os.path.join("static", "app.js"), "opt/ufi-manager/static/app.js", 0o644),
        (os.path.join("static", "i18n.js"), "opt/ufi-manager/static/i18n.js", 0o644),
        (os.path.join("scripts", "ufi-net-apply.sh"), "usr/local/sbin/ufi-net-apply.sh", 0o755),
        (os.path.join("scripts", "ufi-boot-init.sh"), "usr/local/sbin/ufi-boot-init.sh", 0o755),
        (os.path.join("scripts", "ufi-sim-mux.sh"), "usr/local/sbin/ufi-sim-mux.sh", 0o755),
        (os.path.join("scripts", "ufi-modem-ready.sh"), "usr/local/sbin/ufi-modem-ready.sh", 0o755),
        (os.path.join("scripts", "ufi-modem-recover.sh"), "usr/local/sbin/ufi-modem-recover.sh", 0o755),
        (os.path.join("scripts", "ufi-cli"), "usr/local/bin/ufi-cli", 0o755),
        (os.path.join("scripts", "ufi-agent"), "usr/local/bin/ufi-agent", 0o755),
        (os.path.join("automations", "README.md"), "opt/ufi-automations/README.md", 0o644),
        (os.path.join("automations", "00-example.py.sample"), "opt/ufi-automations/hooks/on_event.d/00-example.py.sample", 0o644),
        (os.path.join("systemd", "ufi-sim-mux.service"), "etc/systemd/system/ufi-sim-mux.service", 0o644),
        (os.path.join("systemd", "ufi-modem-ready.service"), "etc/systemd/system/ufi-modem-ready.service", 0o644),
        (os.path.join("systemd", "ufi-net-init.service"), "etc/systemd/system/ufi-net-init.service", 0o644),
        (os.path.join("systemd", "ufi-manager.service"), "etc/systemd/system/ufi-manager.service", 0o644),
        (os.path.join("systemd", "ufi-auto@.service"), "etc/systemd/system/ufi-auto@.service", 0o644),
        (os.path.join("systemd", "adguardhome.service"), "etc/systemd/system/adguardhome.service", 0o644),
        (os.path.join("systemd", "rmtfs-sim-guard.conf"), "etc/systemd/system/rmtfs.service.d/sim-radio-off.conf", 0o644),
        (os.path.join("systemd", "modemmanager-sim-guard.conf"), "etc/systemd/system/ModemManager.service.d/sim-radio-off.conf", 0o644),
    ]
    now_ts = int(time.time())
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel_src, rel_dst, mode in files:
            with open(os.path.join(SRC, rel_src), "rb") as src:
                data = src.read().replace(b"\r\n", b"\n")
            ti = tarfile.TarInfo(name=rel_dst)
            ti.size = len(data)
            ti.mode = mode
            ti.mtime = now_ts
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def install_command(payload: bytes) -> str:
    # Check the complete upload before touching live files. Keep automation edits
    # and replace each program in its own directory, including masked units.
    return r"""set -eu
stage=$(mktemp -d /tmp/ufi-deploy.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
cat > "$stage/update.tgz"
echo "PAYLOAD_HASH  $stage/update.tgz" | sha256sum -c -
tar -xzf "$stage/update.tgz" -C "$stage"
mkdir -p /var/lib/ufi-manager/intel /etc/ufi-manager /opt/ufi-automations/config \
    /opt/ufi-automations/jobs /opt/ufi-automations/services /opt/ufi-automations/logs
tar -tzf "$stage/update.tgz" > "$stage/files"
while IFS= read -r path; do
    case "$path" in opt/ufi-automations/*) [ ! -e "/$path" ] || continue ;; esac
    mkdir -p "/$(dirname "$path")"
    tmp=$(mktemp "/$path.XXXXXXXX")
    cp -p "$stage/$path" "$tmp"
    mv -fT "$tmp" "/$path"
done < "$stage/files"
sync
mount -o remount,noatime,commit=60 / 2>/dev/null || true
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=12M\nRuntimeKeepFree=24M\nForwardToSyslog=no\n' >/etc/systemd/journald.conf.d/99-ufi-ramlog.conf
systemctl restart systemd-journald 2>/dev/null || true
systemctl daemon-reload
systemctl disable openstick-sim-changer.service 2>/dev/null || true
systemctl mask openstick-sim-changer.service 2>/dev/null || true
systemctl enable ufi-sim-mux ufi-modem-ready ufi-net-init ufi-manager
/usr/local/sbin/ufi-sim-mux.sh
if ! pgrep -f '[h]ostapd.*/etc/ufi-manager/hostapd.conf' >/dev/null 2>&1; then
    systemctl restart ufi-net-init
fi
systemctl restart ufi-manager
systemctl is-active ufi-manager
curl -fsS --retry 8 --retry-connrefused --retry-delay 1 --max-time 5 http://127.0.0.1/api/health
""".replace("PAYLOAD_HASH", hashlib.sha256(payload).hexdigest())


def main():
    payload = build_tar_bytes()
    print(f"[1/2] Streaming ufi-manager bundle ({len(payload)} bytes) to {HOST}...", flush=True)
    remote_cmd = install_command(payload)
    proc = subprocess.run(
        [
            "ssh", "-i", KEY,
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=10",
            HOST, remote_cmd,
        ],
        input=payload,
        capture_output=True,
    )
    if proc.stdout:
        print(proc.stdout.decode("utf-8", errors="replace").strip())
    if proc.stderr:
        print(proc.stderr.decode("utf-8", errors="replace").strip(), file=sys.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f"Deploy failed with rc={proc.returncode}")
    print("\n[2/2] DEPLOY OK! Web UI live on http://192.168.68.1 (WiFi) & http://192.168.69.1 (USB)!")


if __name__ == "__main__":
    main()
