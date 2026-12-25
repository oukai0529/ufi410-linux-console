# 高通 410 (MSM8916 / UFI103S / UFI001C / UZ801) 刷机与 9008 救砖指南 (`FLASH_AND_RECOVERY.md`)

**简体中文** | [English](docs/en/FLASH_AND_RECOVERY.md)

> 本指南面向使用同款或兼容高通 410 (MSM8916) USB 无线终端的开发者与 **AI Agent**，完整覆盖原机备份、Windows 11 驱动配置、9008 / Fastboot 刷入 Debian 12、基带固件还原、`UFI-Manager` 部署及底层救砖流程。

---

## ⚠️ 刷机前重要注意事项

1. **先全盘备份！尤其是原机基带校准分区（EFS：`modemst1`、`modemst2`、`fsg`）与原机 `aboot`！**
   - 每一根 410 棒子的 IMEI、射频校准参数都在 `modemst1` / `modemst2` / `fsg` 里。**一旦误抹且无备份，基带会永久无信号、IMEI 归零！**
   - 严禁直接使用他人棒子的 `modemst1/2` 覆盖（会 IMEI 冲突或射频失配）。
2. **确认主板型号与切卡 GPIO**：
   - 拆壳看主板丝印（如 `UFI103S_V02`、`UFI001C`、`UZ801`）。
   - `UFI103S_V02` 外置实体大卡槽由 `GPIO 0~3`（Linux `gpio512=0, 513=0, 514=1, 515=0`）模拟开关控制，且出厂 `openstick-sim-changer.service` 会抢占切回内置 eSIM 贴片卡，必须在 Debian 里 `mask` 掉它（`deploy_ufi_manager.py` 已自动处理）。
3. **不要触碰三大内核红线**：
   - 刷完进入 Debian 12 (Linux 6.4) 后，**绝对不要**读写 `/sys/class/leds/mmc0::/*`、`/sys/kernel/debug/regmap/0-00/registers` 或 QFPROM `0x00..0xBF`，否则会瞬间内核重启。

---

## 第一阶段：Windows 11 驱动环境准备（兼容内存完整性 HVCI）

很多教程提供的 2016 年老版高通驱动（`qcusbser.sys`）在 **Windows 11 开启内核隔离/内存完整性（HVCI）** 时会被系统拦截，导致设备管理器出现黄色感叹号或无法识别 ADB/9008。**无需关闭内存完整性！**按以下步骤处理：

1. **卸载冲突的老旧 2016 驱动**：
   以管理员身份打开 PowerShell，运行仓库自带脚本：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\fix_win11_usb_drivers.ps1
   ```
2. **绑定微软原生 WinUSB 驱动（用于 9008 救砖与 ADB）**：
   - 下载开源工具 [Zadig](https://zadig.akeo.ie/)。
   - **进入 9008 模式**：拔下棒子 → 用卡针**按住正面 Reset 孔不放** → 插入电脑 USB 保持约 3 秒松开（指示灯不亮为正常）。
   - 打开 Zadig → `Options` → 勾选 `List All Devices` → 下拉选中 `QHSUSB__BULK`（USB ID 确认为 **`05C6 : 9008`**）→ 右侧目标驱动选择 **`WinUSB`** → 点击 `Install Driver` / `Replace Driver`。
   - 完成后，你的 Win11 电脑就永久具备免关 HVCI 的纯命令行 9008 读写与救砖能力！

---

## 第二阶段：备份原机全盘与 EFS（强烈建议！）

安装开源命令行 EDL 工具 [`bkerler/edl`](https://github.com/bkerler/edl) 到 Python 虚拟环境（如 `build/tools/edl_venv`），并准备高通 MSM8916 通用引导文件 `prog_emmc_firehose_8916.mbn`（网上 OpenStick / 高通 410 刷机包均附带）：

```bash
# 1. 测试 9008 握手并读取原机分区表
edl printgpt --loader=prog_emmc_firehose_8916.mbn

# 2. 至少备份 EFS 与原机 aboot（关键基带分区）
edl r modemst1,modemst2,fsg,aboot backup_modemst1.bin,backup_modemst2.bin,backup_fsg.bin,backup_aboot.bin --loader=prog_emmc_firehose_8916.mbn

# 3. 强烈建议：直接全盘备份一份完整 4GB 镜像（约 5-8 分钟）
edl rf full_backup_4gb.bin --loader=prog_emmc_firehose_8916.mbn
```
> 妥善保管这份 `full_backup_4gb.bin` 和 EFS 备份在电脑本地，**切勿上传至任何网盘或公开 Git 仓库**。

---

## 第三阶段：准备并刷入 Debian 12 系统

### 方案 A：9008 EDL 模式直刷（最稳，适用于任何系统状态或救砖）
1. 准备一份适用于 MSM8916 410 棒子的 **OpenStick Debian 12 镜像包**（如 `103S-Debian` 或社区 Debian 12 `boot.img` + `rootfs.img` + OpenStick 14 分区 GPT + `lk2nd`）。
2. 参考 [scripts/prepare_debian_flash.py](scripts/prepare_debian_flash.py) 整理待刷分区至 `build/flash_debian/`：
   - **关键秘诀（使能 MPSS 基带）**：如果你原厂是 Android/OpenWRT，注意保留原机能够使能 MPSS 基带的 `aboot`（或确认 `lk2nd` 兼容你原厂基带版本），并将你自己备份的 `modemst1`、`modemst2`、`fsg` 原封不动写回对应分区！
3. 棒子按住 Reset 键进入 `05C6:9008` 模式，执行直刷脚本（带逐分区 SHA-256 校验）：
   ```bash
   python scripts/flash_debian_9008.py
   ```
4. 刷写完毕后拔插棒子（**不按 Reset 键**）正常开机。

### 方案 B：已带 `lk2nd` Fastboot 时的快速刷机
若你的棒子已经刷过 OpenStick `lk2nd` 引导，可按住 Reset 键通电进入 Fastboot 模式（`fastboot devices` 可见），使用 [scripts/flash_debian_fastboot.py](scripts/flash_debian_fastboot.py) 刷入 `boot` 与 `rootfs` 分区。

---

## 第四阶段：首次上电基础配置与基带固件恢复

正常插电开机约 30 秒后，电脑会识别出免驱 **USB RNDIS 网卡**（以及可选的 **WinUSB ADB 设备**）。

1. **提取并还原原机 `/lib/firmware` 基带文件**：
   - 从你自己的原机备份（Android `system/etc/firmware` 或 `modem` 分区）中提取 `mba.mbn`、`modem.b*`、`modem.mdt`、`wcnss.*` 等全部基带固件，拷贝到棒子的 `/lib/firmware/` 目录，确保权限可读。
   - 若基带固件版本与原机不匹配，会出现无法搜网或 `qmi` 报错。
2. **初始化基础系统环境（固定 USB MAC、SSH、lpac eUICC、Avahi）**：
   - 参阅并执行 [scripts/provision_step1_base.py](scripts/provision_step1_base.py)（或通过 SSH 手动安装）：
     - 在 Debian 中安装核心依赖：
       ```bash
       apt-get update
       apt-get install -y python3-aiohttp python3-yaml python3-pil fonts-dejavu-core git \
         modemmanager libqmi-utils network-manager hostapd dnsmasq avahi-daemon curl iptables
       ```
     - 固定 `/usr/sbin/linux-usb-gadget` 中的 RNDIS `host_addr` 与 `dev_addr`（避免每次重启 Win11 弹出新网卡并耗尽 DHCP 地址池）。
     - 扩容 `rootfs` 至全部 eMMC 空间（`resize2fs /dev/mmcblk0p14`）。
3. **（可选）安装网络增强组件**：
   - **AdGuard Home (ARM64)**：从官方 Releases 下载 `AdGuardHome_linux_arm64.tar.gz` 解压至 `/opt/AdGuardHome/AdGuardHome`。
   - **Mihomo (ARM64)**：从官方 Releases 下载 `mihomo-linux-arm64` 放至 `/usr/local/bin/mihomo` 并 `chmod +x`。
   - **lpac v2.3.0 (eUICC)**：安装 `lpac` 及隔离目录 `libqmi 1.36` 至 `/opt/lpac/`（用于支持标准 eUICC 白卡切卡）。

---

## 第五阶段：一键部署 `UFI-Manager` 并验收

1. 生成或配置你的 SSH 免密登录密钥（默认放于 `build/keys/ufi_ed25519`，已在 `.gitignore` 忽略）。
2. 在电脑项目根目录运行一键流式部署脚本：
   ```bash
   python scripts/deploy_ufi_manager.py
   ```
   该脚本会自动：
   - 规范化所有文件的 LF 换行符与当前时间戳（杜绝浏览器旧缓存）；
   - 安装全部 systemd 服务（`ufi-sim-mux`、`ufi-modem-ready`、`ufi-net-init`、`ufi-manager`、`ufi-auto@`、`adguardhome`）；
   - 自动 `mask` 冲突的 `openstick-sim-changer.service`；
   - 启用根分区 `noatime,commit=60` 与纯内存 `journald`；
   - 拉起 `ufi-manager` 并自检 `/api/health`。
3. 浏览器打开 **`http://192.168.69.1`**（账号 `admin` / 密码 `admin123`），确认仪表盘显示运营商/信号/温度与机身绿灯/蓝灯，即大功告成！

---

## 第六阶段：常见故障与变砖急救

<a id="mm-uim"></a>

### 可选的 ModemManager 1.20.4 兼容补丁

仅适用于 Debian 12 arm64 的特定现象。用 `qmicli -d /dev/wwan0qmi0 -p --uim-get-card-status` 确认 Primary GW 为 Slot 1 且应用已就绪，再检查 `--dms-uim-get-state` 和 `--dms-uim-get-pin-status`。如果后两者报无卡及错误 37，原版 MM 仍可能在六次查询后放弃。这些命令只查询，不提交密码。输出含私人信息，不要直接贴到公开日志。

- 补丁只针对错误 37，转用上游已有的 UIM 卡及锁状态检查。PIN/PUK 检查保持生效。**它不能让实际无卡或未收到 ATR 的卡槽恢复接触。**
- 在单独的 Debian 12 arm64 构建环境中准备 ModemManager 构建依赖、`meson`、`ninja-build`、`patchelf`、`patch` 与 `libqmi 1.32.2`。从 [Debian 源码库](https://deb.debian.org/debian/pool/main/m/modemmanager/) 下载 `modemmanager_1.20.4.orig.tar.xz`，执行 `bash scripts/build_modemmanager_uim.sh modemmanager_1.20.4.orig.tar.xz ModemManager-ufi-uim1`。脚本校验原包哈希并应用 `scripts/modemmanager-1.20.4-uim.patch`，不改系统服务。原项目遵循 GPL，详见源码包 COPYING。
- 真机先备份 `/usr/sbin/ModemManager`、服务单元及所有覆盖项，检查 `systemctl cat ModemManager`。本板原命令含 `--test-quick-suspend-resume`。保持系统包及其参数。把新程序和 `scripts/mm-ufi-launcher.sh` 以 root 所有、0755 放到 `/usr/local/lib/ufi-manager/`。先核对传输哈希、`--version` 和 `ldd -r`，然后用 `sha256sum /usr/sbin/ModemManager /usr/local/lib/ufi-manager/ModemManager-ufi-uim1 > /usr/local/lib/ufi-manager/ModemManager-ufi-uim1.sha256` 记录两份二进制，清单仅 root 可写。
- 本板新增 `/etc/systemd/system/ModemManager.service.d/zz-ufi-uim.conf` 如下。准备备用网络后执行 `systemctl daemon-reload` 和 `systemctl restart ModemManager`。检查 SIM 对象、注册和短信列表接口，勿发布标识或短信内容。两份二进制任一变化会回退到系统程序。手工回退时仅移走新增覆盖项，重新加载单元并重启该服务。无需重启整机。

```ini
[Service]
ExecStart=
ExecStart=/usr/local/lib/ufi-manager/mm-ufi-launcher.sh --test-quick-suspend-resume
```

### 既有 Debian 设备更新 USB 初始化

正常升级运行第五阶段的部署程序即可。它会校验收到的完整压缩包、逐文件替换并保留已有自动化示例和说明。普通升级不替换系统 USB 脚本。仅当本型号使用原有 `gc` 复合设备配置且电脑端地址漂移时，再单独处理 USB。不要为此重跑写入引导分区的首次初始化器。

1. 先确认通过上级 WiFi 的 SSH 可以登录同一台设备。保留该连接，备份 `/usr/sbin/linux-usb-gadget`。检查本机定制项，确认 `gc`、`adbd`、`linux-adbd-utils.service` 和 `g1` 布局与本项目一致。
2. 从校验过的发行包取 `scripts/linux-usb-gadget`，保留 LF 换行。上传到目标同目录的新临时文件，核对两端 SHA-256，执行 `sh -n`，将权限设为 755，执行 `sync`，用同目录重命名替换后再次同步。
3. 在 WiFi SSH 运行 `systemctl restart linux-adbd-utils`，期间 USB 会断开。核对电脑获得 `192.168.69.10`，访问 `http://192.168.69.1/api/health`，核对 ADB。失败时通过保留的 WiFi SSH 恢复备份并重启同一单元。
4. 如果 Python 报 `LIBUSB_ERROR_ACCESS` 且 `adb devices` 已列出设备，请直接用 `adb -s 0123456789 shell` 或 USB SSH。请先核对设备序列号。

### 通电后长时间蓝白灯，管理页不可用

先用同一局域网的路由器客户端列表查 IPv4 地址，直接访问 `http://<设备IP>/api/health`。若显示 `"ok": true`，请用同一地址打开首页。上级 WiFi 连接成功后，单射频设备会关闭热点。域名解析失败时仍可用 IP。

若首页和健康检查均无响应，接入电脑再检查 `http://192.168.69.1`。用 SSH 或 USB ADB 运行以下只读检查。

```sh
systemctl list-jobs --no-pager
systemctl --failed --no-pager
systemctl show ufi-net-init adguardhome ufi-manager -p Id -p ActiveState -p SubState
journalctl -b -o short-monotonic -u ufi-net-init -u adguardhome -n 25 --no-pager
cat /sys/fs/ext4/mmcblk0p14/errors_count
```

旧版若显示网络初始化一直处于 `activating`，而 AdGuard Home 和管理程序一直等待，检查 `ufi-net-apply.sh` 是否同步启动 AdGuard Home。部署含 `systemctl --no-block start adguardhome` 的修复版本。进程号随启动变化，不能照抄上次的 PID。ext4 的 `recovery complete` 表示日志回放完成。若出现持续 I/O 错误或根分区只读，先保护数据再离线检查，切勿在已挂载根分区上执行修复。

| 症状 | 原因 | 急救方案 |
|---|---|---|
| **连错上级 WiFi 找不到棒子 IP，热点也不见了** | STA 模式正在尝试连接错误/不可达的 WiFi | **方法 1**：插电运行状态下**长按 Reset 键 2 秒**强制拉起 `UFI-410-Manager` 热点；<br>**方法 2**：直接插电脑 USB 访问固定地址 `http://192.168.69.1`。 |
| **插入电脑 USB 有 RNDIS 网卡但 SSH/网页连不上** | 宿主机开了 Clash/FlClash TUN 劫持了私有网段，或 Windows 防火墙拦截 | 1) 在代理软件放行 `192.168.69.0/24`；<br>2) 直接运行 `python scripts/ufi_adb.py shell "ip a"`——ADB 走纯 USB 通道，**无视一切网络栈和防火墙**！ |
| **开机读不到 SIM 卡** | 先区分射频、Slot 1 及 ModemManager 状态 | 查 `/var/lib/ufi-manager/sim-startup.log` 和系统事件 `sim-health`。已就绪但服务过期时用“重新检测 SIM”。持续无卡或无应答时先准备备用 DNS，再断电检查卡框和触点。勿反复热恢复。 |
| **刷坏内核/误删系统文件导致无法启动** | 系统软件分区损坏（9008 硬件引导层不可覆写，仍可恢复） | 拔下设备 → **按住 Reset 键不放**插入电脑 USB 3 秒 → 确认设备管理器出现 `QHSUSB__BULK (05C6:9008)` → 使用 `edl wf full_backup_4gb.bin` 恢复全盘备份，或重新执行 `python scripts/flash_debian_9008.py` 即可恢复。 |
