"""Exercise the actual Bash scripts against temporary files and fake device commands."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / "ufi-manager"
GIT_BASH = Path("C:/Program Files/Git/bin/bash.exe")
BASH = str(GIT_BASH) if os.name == "nt" and GIT_BASH.exists() else shutil.which("bash")

STUBS = r"""
ip() {
    if [[ $* == 'link show wlan0' && $scenario == usb ]]; then return 1; fi
    if [[ $* == '-4 -o addr show wlan0' ]]; then echo '3: wlan0 inet 192.0.2.2/24'; fi
    return 0
}
nmcli() {
    echo "nmcli $*" >> calls
    case "$*" in
        *'TYPE connection show') echo 802-11-wireless ;;
        *'DEVICE,STATE dev')
            case "$scenario" in
                sta) echo wlan0:connected ;;
                error) return 1 ;;
                *) echo wlan0:disconnected ;;
            esac ;;
    esac
}
systemctl() { echo "systemctl $*" >> calls; }
busctl() {
    echo "busctl $*" >> calls
    case "$*" in
        *GetHostName) if [[ $scenario == normal ]]; then echo 's "ufi"'; else echo 's "ufi-2"'; fi ;;
        *ResolveHostName*) [[ $scenario == occupied ]] ;;
    esac
}
nohup() { [[ $scenario != ap_error ]]; }
pgrep() { return 1; }
pkill() { return 1; }
sleep() { :; }
sysctl() { :; }
iw() { :; }
iptables() { :; }
modprobe() { :; }
"""


@unittest.skipUnless(BASH, "requires Bash (Git Bash on Windows)")
class BootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        (self.work / "etc/ufi-manager").mkdir(parents=True)

    def run_script(self, name, scenario="sta", mode="ap_sta", success=True):
        code = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        if name == "ufi-boot-init.sh":
            # Only exercise the early mDNS branch. Never run mounts or setup on the host.
            code = code.split("# 0. eMMC", 1)[0] + "\nexit 99\n"
        for directory in ("etc", "run", "opt", "sys", "proc", "tmp"):
            code = code.replace(f"/{directory}/", f"./{directory}/")
        proc = subprocess.run(
            [BASH, "--noprofile", "--norc", "-s", "--", mode],
            input=f"scenario={scenario}\n" + STUBS + code, encoding="utf-8",
            cwd=self.work, capture_output=True, timeout=10,
        )
        self.assertEqual(proc.returncode == 0, success, proc.stderr)
        return proc.stdout

    def network(self, scenario, agh, mode="ap_sta"):
        if agh:
            (self.work / "etc/ufi-manager/adguard-active").touch()
        if agh is True:
            binary = self.work / "opt/AdGuardHome/AdGuardHome"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\n", encoding="utf-8")
            binary.chmod(0o755)
        output = self.run_script("ufi-net-apply.sh", scenario, mode, scenario != "ap_error")
        conf = (self.work / "etc/dnsmasq.d/ufi-manager.conf").read_text()
        calls = (self.work / "calls").read_text().splitlines()
        self.assertIn("interface=usb0", conf)
        self.assertIn("systemctl restart dnsmasq", calls)
        self.assertIn("systemctl --no-block start avahi-daemon", calls)
        self.assertEqual("port=0" in conf, agh is True)
        self.assertEqual([s for s in calls if "adguardhome" in s],
                         ["systemctl --no-block start adguardhome"] if agh is True else [])
        return output, conf, calls

    def test_sta_with_adguard(self):
        output, conf, _ = self.network("sta", True)
        self.assertIn("mode=sta_connected", output)
        self.assertNotIn("interface=wlan0", conf)

    def test_missing_upstream_falls_back_to_ap(self):
        output, conf, calls = self.network("offline", True)
        self.assertIn("mode=ap_fallback", output)
        self.assertIn("interface=wlan0", conf)
        self.assertIn("nmcli --wait 0 dev connect wlan0", calls)

    def test_nmcli_error_without_adguard(self):
        output, conf, _ = self.network("error", False)
        self.assertIn("mode=ap_fallback", output)
        self.assertIn("address=/ufi.local/192.168.68.1", conf)

    def test_forced_ap(self):
        output, conf, _ = self.network("sta", True, "ap_4g")
        self.assertIn("mode=ap_4g", output)
        self.assertIn("interface=wlan0", conf)

    def test_missing_wifi_and_missing_adguard_binary(self):
        output, conf, _ = self.network("usb", "missing")
        self.assertIn("USB only", output)
        self.assertIn("address=/ufi.local/192.168.69.1", conf)

    def test_hostapd_failure_keeps_usb(self):
        _, conf, _ = self.network("ap_error", True, "ap_4g")
        self.assertNotIn("interface=wlan0", conf)

    def test_mdns_retry_respects_live_owners_and_custom_names(self):
        config = self.work / "etc/avahi/avahi-daemon.conf"
        config.parent.mkdir()
        calls = self.work / "calls"
        for scenario in ("normal", "occupied", "custom", "stale"):
            with self.subTest(scenario=scenario):
                config.write_text("host-name=custom" if scenario == "custom" else "host-name=ufi")
                calls.write_text("")
                self.run_script("ufi-boot-init.sh", scenario, "--retry-mdns-name")
                self.assertEqual("SetHostName s ufi" in calls.read_text(), scenario == "stale")

    def test_mux_keeps_selected_pin_high(self):
        for number in range(512, 516):
            pin = self.work / f"sys/class/gpio/gpio{number}"
            pin.mkdir(parents=True)
            (pin / "direction").write_text("out")
            (pin / "value").write_text("1" if number == 514 else "0")
        self.run_script("ufi-sim-mux.sh")
        pin = self.work / "sys/class/gpio/gpio514"
        self.assertEqual((pin / "direction").read_text(), "out")
        (pin / "direction").write_text("in")
        self.run_script("ufi-sim-mux.sh")
        self.assertEqual((pin / "direction").read_text().strip(), "high")

    def test_mux_and_ready_respect_sim_radio_off_flag(self):
        flag = self.work / "etc/ufi-manager/sim-radio-off"
        flag.write_text("1\n", encoding="utf-8")
        for number in range(512, 516):
            pin = self.work / f"sys/class/gpio/gpio{number}"
            pin.mkdir(parents=True)
            (pin / "direction").write_text("out")
            (pin / "value").write_text("1" if number == 514 else "0")
        rproc = self.work / "sys/devices/platform/soc@0/4080000.remoteproc/remoteproc/remoteproc0"
        rproc.mkdir(parents=True)
        (rproc / "name").write_text("4080000.remoteproc")
        (rproc / "state").write_text("running")

        self.run_script("ufi-sim-mux.sh")
        self.assertEqual((self.work / "sys/class/gpio/gpio513/value").read_text().strip(), "1")
        self.assertEqual((self.work / "sys/class/gpio/gpio514/value").read_text().strip(), "0")
        self.assertEqual((rproc / "state").read_text().strip(), "stop")

        ready_calls = self.work / "ready_calls"
        ready_code = (ROOT / "scripts/ufi-modem-ready.sh").read_text(encoding="utf-8")
        for directory in ("etc", "usr", "dev"):
            ready_code = ready_code.replace(f"/{directory}/", f"./{directory}/")
        stub_qmi = 'qmicli() { echo "qmicli $*" >> ready_calls; }\n'
        proc = subprocess.run(
            [BASH, "--noprofile", "--norc", "-s"],
            input=stub_qmi + ready_code, encoding="utf-8",
            cwd=self.work, capture_output=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(ready_calls.exists())

    def test_usb_restart_sets_addresses_before_adding_adb(self):
        code = (ROOT.parent / "scripts/linux-usb-gadget").read_text(encoding="utf-8")
        # Represent the configfs link by a marker file, including on Windows
        # where regular accounts often cannot create symlinks.
        code = code.replace('[ -L "$link" ]', '[ -f "$link" ]')
        for directory in ("sys", "dev"):
            code = code.replace(f"/{directory}/", f"./{directory}/")
        setup = r"""
set -eu
mkdir -p ./dev/usb-ffs/adb ./sys/class/net/usb0
echo dynamic > ./sys/class/net/usb0/address
mountpoint() { [[ -f ./dev/usb-ffs/adb/mounted ]]; }
umount() { rm ./dev/usb-ffs/adb/mounted; }
mount() { touch ./dev/usb-ffs/adb/mounted ./dev/usb-ffs/adb/ep1; }
adbd() { :; }
gc() {
    echo "gc $*" >> calls
    case "$*" in
        '-a rndis')
            target=$CONFIGFS/functions/rndis.rndis.1
            marker=$CONFIGFS/configs/c1.1/rndis.1
            mkdir -p "$target/os_desc/interface.rndis" "$CONFIGFS/configs/c1.1" "$CONFIGFS/os_desc"
            touch "$marker"
            echo bound > "$CONFIGFS/UDC" ;;
        '-d') echo > "$CONFIGFS/UDC" ;;
        '-a ffs') [[ -f "$marker" && -f "$target/host_addr" ]] ;;
        '-e') echo bound > "$CONFIGFS/UDC" ;;
    esac
}
readlink() { echo "$target"; }
unlink() { [[ ! -s "$target/dev_addr" ]] && rm "$1"; }
ln() {
    [[ "$2" == "$target" && ! -e "$marker" ]] || return 1
    [[ $(cat "$target/host_addr") == '02:00:c2:a7:5c:18' ]] || return 1
    [[ $(cat "$target/dev_addr") == '02:00:c2:a7:5c:19' ]] || return 1
    touch "$marker"
}
ip() { echo "ip $*" >> calls; }
touch ./dev/usb-ffs/adb/mounted
"""
        proc = subprocess.run(
            [BASH, "--noprofile", "--norc", "-s", "--", "setup"],
            input=STUBS + setup + code, encoding="utf-8", cwd=self.work,
            capture_output=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        calls = (self.work / "calls").read_text().splitlines()
        self.assertEqual([s for s in calls if s.startswith("gc ")],
                         ["gc -a rndis", "gc -d", "gc -a ffs", "gc -e"])
        self.assertIn("ip link set dev usb0 address 02:00:c2:a7:5c:19", calls)


if __name__ == "__main__":
    unittest.main()
