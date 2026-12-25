# UFI103S_V02 (MSM8916 / Qualcomm 410) Linux 无线终端与通信管理平台 — 技术交接与进度文档

**简体中文** | [English](docs/en/HANDOVER.md)

> **用途**：本文件随每个研发里程碑同步更新并提交至 Git。若发生任务中断或更换协作 AI Agent（如 Codex / Claude Code 等），接手者只需阅读本文件、[AGENT_DEV_GUIDE.md](AGENT_DEV_GUIDE.md) 与 `git log`，即可完整衔接硬件参数、接口规范、已知内核限制与扩展机制。

---

## 1. 硬件与原始资料档案

| 项目 | 详情 |
|---|---|
| 主板型号 | `UFI103S_V02`（内部电路兼容 `thwc,ufi001c`，外观标 `LTE无线数据终端 USB Dongle Wifi`） |
| SoC / 架构 | Qualcomm Snapdragon 410 (`MSM8916`)，4× Cortex-A53 `aarch64`（可选频率 `200/400/800/1000 MHz`，调度器 `powersave/schedutil/performance`） |
| 片上温度传感 | 内核未编译 `qcom_tsens`，但已在 `system_ctl.py` 通过只读映射 QFPROM 非安全校准区 (`0x0005c000+0xD0..0xD7,0xEF`) 与 TSENS 状态寄存器 (`0x004a9030`) 实现 **5 路片上核心（CPU0-1 / CPU2-3 / GPU / Modem0 / Modem1）0.1°C 精度实时硬件测温** |
| 内存 / 存储 | `512 MB` RAM（MPSS 基带开启后内核可用 `372.7 MB` + LZ4 ZRAM `256 MB`，常驻仅占 `~112 MB`）/ `4 GB` eMMC（已扩容 `rootfs` 至 `3.3 GB`，已挂载 `noatime,commit=60` + 纯内存 `journald`，剩余 **`~2,485 MB`**） |
| 基带固件与 IMEI | 原机 EFS 已从本地备份无损恢复；58 个 `/lib/firmware` 基带文件已写入；固件版本 `UFI103_CT 20220801`；原机合法 TAC 唯一 IMEI（已脱敏，机内实时读取） |
| 实测射频频段 | 电信定制射频前端，硬件支持 LTE FDD **`B1 (2100) / B3 (1800) / B5 (850)`** + WCDMA `B1/B2/B5/B8` + GSM `850/900/1800/1900`（无硬件 TDD B38–41 滤波器，单主天线 `1x1 SISO`，无 VoLTE/IMS 固件） |
| WiFi | 单频 `2.4 GHz`（`WCN3620` / `wcn36xx`，MAC `02:00:c2:a7:5c:17`）。主线 Linux 6.4 单射频不支持 AP+STA 并发，采用**智能 STA + 16s 自动 AP 回退 + Reset 键 2 秒强开热点** |
| SIM 卡槽 | 标准大 SIM 卡槽（由 GPIO `512=0, 513=0, 514=1, 515=0` 硬件模拟开关切换至外置物理卡槽） |
| 供电 / 特性 | USB `5V 1A`（建议配正规品牌 5V 1A/2A USB-A 充电头）无电池（断电丢 RTC 时间，已内置 NTP + HTTP Date 双通道自动校时与早期 `1970` 时间戳回溯修正）；正面 Reset 针孔键映射到 `/dev/input/event0` |
| 原始全盘黄金备份 | 本地备份（未纳入公开仓库，含完整原机 GPT、使能 MPSS 的 `aboot.bin` 及原机 EFS `modemst1/modemst2/fsg`） |
| 已刷入系统 | **Debian 12 Bookworm**（Linux `6.4.0-rc4-jsbsbxjxh66-compile+` `aarch64`，OpenStick 14 分区布局，`aboot` 为 `123.bin` MPSS 使能版 `lk2nd`） |
| 实体 eUICC 白卡 | 标准 GSMA SGP.22 v2.2.2（Eastcompeace / ECP，支持网页端通过 `lpac v2.3.0` + QMI UIM 一键读取与切换 Profile） |

---

## 2. 访问凭据与网络信息（全部实测在线）

| 服务 | 地址 / 端口 | 账号 / 密码 / 备注 | 当前状态 |
|---|---|---|---|
| **WiFi 管理热点 (AP)** | SSID: **`UFI-410-Manager`**<br>IP: **`http://192.168.68.1`** / **`http://ufi.local`** | 默认热点密码：**`ufi12345678`**（WPA2-CCMP） | 仅热点模式或智能模式回退时广播。上级 WiFi 已连接时通过路由器访问。 |
| **USB RNDIS 网卡** | **`http://192.168.69.1`**（固定设备端 MAC `02:00:c2:a7:5c:19`、主机端 MAC `02:00:c2:a7:5c:18` 固定分配 `192.168.69.10`，**不下发默认网关，不抢电脑上网**） | 免驱即插即用（VID `1d6b` / PID `0104` IAD + MS OS RNDIS + ADB） | **在线** |
| **Web 管理台 (`UFI-Manager`)** | `http://192.168.68.1` / `http://192.168.69.1` / `http://ufi.local` | 默认账号 **`admin`** / 密码 **`admin123`**（含网页端 Root 命令行终端与远程 API） | **在线（`ufi-manager.service`）** |
| **SSH 底层登录** | `ssh root@192.168.69.1` 或局域网 `ssh root@ufi.local`（脚本 `scripts/usb_ssh.ps1`） | 密码 **`ufi410root`**；免密私钥 `build/keys/ufi_ed25519` | **在线（`ssh.service`）** |
| **原生 WinUSB ADB** | `build/tools/edl_venv/Scripts/python.exe scripts/ufi_adb.py shell "..."`（序列号 **`0123456789`**） | 绕过一切主机防火墙/TUN 代理直连 USB 底层 shell & push/pull | **在线** |
| **mDNS 本地域名** | `http://ufi.local`（`avahi-daemon`，`host-name=ufi`） | 接入上级 WiFi 后同一局域网免查 IP 直接访问 | **在线（`avahi-daemon`）** |

> **保密约定**：机内 `/var/lib/ufi-manager/ufi.db` 与 NetworkManager 已保存用户的真实多邮箱 SMTP 转发通道及常用上级 WiFi 凭据；所有敏感密码与个人隐私仅存于棒子本地数据库，**严禁写入任何纳入 Git 的源码或文档**。

---

## 3. 实测避坑清单与深层内核发现（接手 Agent 必读！严禁回退！）

1. **⚠️ 硬件禁令 #1 — 绝不可触碰 `/sys/class/leds/mmc0::/*`**：在此 MSM8916 Linux 6.4 内核中读写 `mmc0::` 伪 LED 触发器会引发**瞬间内核 Panic 重启**。`apply_led_mode()`、网页终端 `exec_shell_command()` 与 `manage_file_sync()` 均已内置拦截。
2. **⚠️ 硬件禁令 #2 — 绝不可读取 QFPROM 安全行 (`0x0005c000+0x00..0xBF`) 或扫描 `/sys/kernel/debug/regmap/0-00/registers`**：
   - `0x0005c000` 前 `0xC0` 字节受高通 TrustZone XPU 硬件防火墙保护，越界读取会触发 **TrustZone XPU 安全违规瞬时硬件复位**！读取 TSENS 双点温度校准值时，**只能按字节精准切片 `0xD0..0xD7`（8 字节）与 `0xEF`（1 字节）**（已在 `system_ctl.py:_load_msm8916_tsens_calib()` 严格固化并实测稳定）。
   - 同理禁止全量读取 `/sys/kernel/debug/regmap/0-00/registers`（会遍历 PM8916 全部 65536 个 SPMI 寄存器并触碰 PON/WDOG 寄存器）。
3. **⚠️ 24/7 稳定性关键修复 — Linux 6.4 `rpmsg` `wwan0qmi0` 端口掉线热恢复 (`ufi-modem-recover.sh` + 看门狗)**：
   - 长时间驻网遇到基站下发 `[cm] emm-detached` 并重启 `ModemManager` 时，Linux 6.4 `rpmsg` 偶发 `wwan wwan0: port wwan0qmi0 disconnected`，导致 `ModemManager` 报 `No modems were found`。
   - 仅在 QMI 端口确实消失时才自动调用 `ufi-modem-recover.sh`。通过 `rmtfs -P` 管理蜂窝 `4080000.remoteproc`，不得触碰 WLAN。连续 4 轮缺失才开始处理，自动恢复间隔至少 300 秒，连续失败两次后停止。缺少 SIM 不能触发整机重启。
4. **⚠️ USB RNDIS 随机 MAC 耗尽 DHCP 地址池修复**：
   - 默认 configfs RNDIS 每次重启随机生成 `host_addr`，配合持久化 `/var/lib/misc/dnsmasq.leases` 在多次重启后会耗尽 DHCP 池（`DHCPDISCOVER(usb0) no address available`）并导致 Win11 反复弹窗识别为新网络。
   - 已在 `/usr/sbin/linux-usb-gadget` 与 `provision_step1_base.py` 固定 `host_addr=02:00:c2:a7:5c:18` / `dev_addr=02:00:c2:a7:5c:19`，并将 `dnsmasq` 租约迁入内存 `/tmp/dnsmasq.leases` + 扩容 `192.168.69.10~240`。
5. **⚠️ `UFI103S_V02` 外置卡槽 SIM MUX GPIO + `DMS online` & UIM 掉卡冷启动握手**：
   - `ufi-sim-mux.service` 开机拉高 `gpio514=1`（`512=0,513=0,514=1,515=0`）切至外置卡槽，并彻底 `mask` 冲突的 `openstick-sim-changer.service`。
   - `sim_slot.py` 仅解析 Slot 1，核对 DMS 与卡应用。限次操作和日志见下方 2026-12-26 记录。拨号前同步初始 EPS 承载 APN。
6. **⚠️ `wcn36xx` 无线与 4G 上下行非对称速率成因与优化结论**：
   - 已永久关闭 `wcn36xx` BMPS 省电、迁至 `Ch 11` + `SHORT-GI-20`、开启 4 核 `RPS/XPS`、4MB TCP 窗口、`txqueuelen=150` 及 `iptables mangle` 下行 `DSCP/TOS -> TID 0` 归一化（防止运营商下行 QoS DSCP 触发 `wcn36xx` 多 TID BA 队列停顿），实测手机无线上传达 **`30.2 Mbps`**，`wwan0` 直连及内核 NAT 转发下行达 **`16.3 ~ 21.7 Mbps`**。
   - 晚高峰高负荷小区出现“上行 30Mbps、下行 1~3Mbps”由两层硬件客观因素叠加：① 本机为电信定制射频（仅 FDD `B1/B3/B5` + 单天线 `1x1 SISO` 无副天线分集与 CA，无移动大容量 TDD `B38–41`），在实测区域内 `B1/B5` 归属中国电信 (`46011`)，中国移动卡仅能驻留单一 `FDD B3`——FDD 上下行频谱独立（各 20MHz），晚高峰下行频谱拥塞而上行相对空载；② 主线开源 `wcn36xx` 驱动的 WiFi 发送路径受固件速率控制与 DXE 中断批处理限制，无线下行上限低于无线上行。已在 Web 界面提供 **LTE B1/B3/B5 锁频功能**，使用支持多频段的 SIM 卡时可按需切换至空载的 `B1` 或低频 `B5`。
7. **⚠️ 闪存免磨损、前端防旧缓存机制与宿主机 FlClash 代理提醒**：
   - 根分区已启用 `noatime,commit=60`、`journald` 纯内存 `Storage=volatile (12MB)`、`/tmp` `tmpfs (64MB)` 及每小时 SQLite 定量裁剪 + `wal_checkpoint(TRUNCATE)`。
   - **三层防浏览器旧缓存混载**：`scripts/deploy_ufi_manager.py` 在打包 `tarfile.TarInfo` 时强制写入当前 `mtime`（杜绝 `1970-01-01` 导致 `aiohttp` 对 F5 返回 `304 Not Modified` 混载旧 CSS/JS/HTML）；`app.py` 对 `/` 与 `/static/*` 注入 `Cache-Control: no-cache, no-store, must-revalidate`；`index.html` 带静态资源版本号并内联关键 SVG 尺寸防护样式。
   - 宿主机运行 FlClash TUN 时，在宿主机命令行访问 `192.168.69.1` 务必加 `--noproxy '*'`（或直接使用无视一切网络栈的 `ufi_adb.py`）。

---

## 4. 里程碑进度（M0–M12.1 及后续维护）

### 2026-12-26 外置 SIM 识别、基带管理兼容与 DNS 启动顺序

- 分别检查外置 Slot 1 和 ModemManager。槽位状态为 `absent`、`power-down` 或 `no-atr-received` 时，先排查卡片应答。若 UIM 显示 `present/ready` 且 Primary GW 为 1，旧 DMS 接口却报 `not-present` 和 PIN 状态错误 37，ModemManager 1.20.4 可能误报 `sim-missing`。此时可用下方可选补丁处理。
- 冷启动可长时间停在 DMS `shutting-down`。确认两次后再请求一次 online 并回读。启动时只选通一次 MUX，网络和 DNS 不再等待 UIM 握手。运行时关闭使用射频低功耗，持久关闭标志阻止下一次开机拉起基带。切换开关不再盲目复位卡片，识卡成功要有外置卡就绪及有效 MM 对象。不要用反复开关做压力测试。
- 每次内核启动共享 `/run/ufi-slot1-attempt`。启动只对持续无 ATR 或疑似拔卡允许一组 OFF/ON。确认已掉电时仅 ON。若一组操作后回读仍是掉电，至少等 120 秒且再次确认掉电才可补一次 ON。无卡、PIN/PUK、初始化或查询异常不会触发断电。后台发现已就绪的卡与 MM 状态冲突时，先回读再最多重新探测一次。刷新页面不会复位。启动摘要仅保留 12 条，见 `/var/lib/ufi-manager/sim-startup.log` 和 `sim-health` 事件，时间以开机秒数为准。
- 恢复脚本持有进程锁。Python 在拉起脚本前释放同一文件锁并保留异步互斥。竞争退出 75，跳过退出 3，未就绪退出 2，不以命令发出或返回零判定卡已恢复。数据禁用、漫游保护、飞行模式和卡状态也用于延时重拨判定。若本机是路由器的 DNS，重启或换电源前请先准备备用网络并确认队列、数据库及落盘状态。
- **硬件兼容性**。部分 410 棒子与某些 SIM 卡之间可能存在电气兼容性问题。软件无法保证所有组合都能稳定识卡。请勿循环复位卡槽。
- **可选系统级兼容补丁**见 [刷机与恢复指南](FLASH_AND_RECOVERY.md#mm-uim)。项目的常规 Python 部署不会替换系统包。只有确认 DMS 错误 37 和 UIM 就绪相矛盾时才需要此补丁。已装补丁的设备若系统包变更，启动器将使用发行版程序，需要重新检查兼容性。

### 2026-12-25 漫游 SMS 诊断、QMI 兜底与 AdGuard DNS 本机接管

> 以下为历史实现记录。多轮复位、读取状态时自愈和旧版关闭顺序已由 2026-12-26 的策略取代。

- **漫游驻网与 SMS 超时边界确认（零流量消耗）**：
  - 确认 `roam_guard_enabled=true`、`mobile_data_enabled=false`、`wwan0` 保持 `DOWN`、`rx_bytes/tx_bytes` 均为 `0`，无任何漫游流量消耗。
  - 在 MCC/MNC `45507` 漫游驻留 `46011` LTE 场景下，周边扫描无 2G/3G 回落网络（`46000`/`46001` 禁止接入）。`UFI103_CT 20220801` 固件不含 VoLTE/IMS 与 CDMA2000 1x。实测调试日志下 `ModemManager` 通过 `QMI WMS Raw Send (0x0020)` 发送 `gsm-wcdma-point-to-point` 短信后等待 45 秒无 `RP-ACK`/错误 TLV，最终超时（`Timeout was reached`）。需要收发短信的漫游卡建议放入支持 VoLTE 的手机交叉验证账户状态与 IMS 短信依赖。
- **蜂窝状态与恢复逻辑修复 (`ufi-manager/modem_ctl.py`)**：
  - 新增 `get_qmi_serving_system()` 兜底：当 `ModemManager` 滞后显示 `enabling` / `--` 时，直接读取 QMI NAS 服务系统状态补全 `registration_state`、`is_roaming`、`operator_code`、`operator_name` 与 `access_tech`，确保漫游硬锁及时生效并标记 `qmi_reg_fallback`。
  - `_get_active_apn()` 补充 `45507` -> `ctnet` 映射；SMS 创建与发送失败时将具体错误信息写入 `system_events`；修复 `recover_mpss()` 误将 `BUSY:` 输出判为恢复成功的问题。
- **AdGuard Home DNS 诊断修复 (`ufi-manager/dns_ctl.py` / `static/{index.html,app.js}`)**：
  - 排查确认 `adguardhome.service`（`v1.0.2`，`104,050` 条 `anti-AD` 规则，约 `52 MB` RSS）运行与拦截均正常，此前无查询痕迹与无感知效果的根因在于：上级路由器 DHCP 与 IPv6 RDNSS 未将局域网设备指向本机 IP，且本机 `/etc/resolv.conf` 仍沿用上游 DNS。
  - 新增 `_sync_host_dns()`：启用时为当前 `wlan0` WiFi 配置 `ipv4.dns "127.0.0.1 223.5.5.5"` 与 `ignore-auto-dns yes`（禁用时还原），并在状态接口返回 `lan_ipv6`、`host_dns_self`、`host_nameservers`、`lan_clients` 与 `lan_clients_count`；修复查询日志将 `NotFilteredNotFound` 误判为 `blocked: true` 的判定（改用 `reason.startswith("Filtered")`）。
  - 前端 `tab-dns` 新增 `dnsClientBanner`：局域网客户端数为 0 时提示路由器 DHCP、IPv6 RDNSS 与本机代理 DNS 检查项；有客户端接入时展示已识别 IP 列表。同步更新 `scripts/gen_docs_screenshots.py` mock 字段并新增 `tests/test_hk_dns.py` 回归测试（全部通过）。
  - 真机原始文件已备份至 `/root/ufi-before-hk-dns-20261225/`（含 `SHA256SUMS`）。
- **SIM 物理断电与基带射频隐身关闭 (`sim_radio_disabled`)**：
  - 新增持久化标志 `/etc/ufi-manager/sim-radio-off` 与 SQLite 设置 `sim_radio_disabled`，配套 `rmtfs.service.d/sim-radio-off.conf` 与 `ModemManager.service.d/sim-radio-off.conf`（`ConditionPathExists=!/etc/ufi-manager/sim-radio-off`），确保断电重启后在任何时刻均不会向基站发起注册。
  - `ufi-sim-mux.sh`、`ufi-modem-ready.sh` 与 `ufi-modem-recover.sh` 均已识别该标志；`modem_ctl.py` 新增 `set_sim_radio_disabled()`（关闭顺序：写标志 → 断开数据 → QMI `low-power` 注销并断 `UIM` 供电 → 停 `ModemManager`/`rmtfs` → 停 `4080000.remoteproc` [绝不触碰 WiFi `a204000.remoteproc`] → 设 `gpio513=1, gpio514=0` 物理断开外置卡槽；开启按逆序完整恢复）。
  - `app.py` 看门狗在关闭状态下静音且不触发重启自愈；智能 LED 不再误报黄灯告警（上级 WiFi 在线保持绿灯常亮）；新增 `POST /api/cellular/sim-power` 与管理台首页快捷开关、`#simOffBanner` 及蜂窝页启停按钮。
  - 同步更新 `scripts/gen_docs_screenshots.py` mock 字段，新增 `tests/test_sim_power.py` 与 `tests/test_boot.py` 标志位回归测试；真机原件已备份至 `/root/ufi-before-sim-power-20261225/`（含 `SHA256SUMS`）。
- **SIM 重启竞态修复 (`modem_ctl.py` / `app.py` / `ufi-sim-mux.sh`)**：
  - 新增 `is_sim_busy()` 看门狗宽限窗（重新开启 SIM 后保留 30–45s 静音窗口，防止 5s 看门狗在 MPSS 初始化中途误触发 `recover_mpss()`）。
  - 为 `get_status()` 内的 `sim-missing` 自愈逻辑加装 `_recover_lock` 串行锁与次数上限（`<= 3`），并在 QMI 已返回 `Card state: 'present'` / `Application state: 'ready'` 时仅唤醒 DMS 与重启 `ModemManager`（不再重复调用 `ufi-modem-ready.sh` 误断卡槽供电）。
  - 调整 `ufi-sim-mux.sh` 引脚顺序为先选通外置卡槽（`gpio514=1`）再使能多路开关（`gpio513=0`），避免模拟开关切换毛刺。
  - 将 `ufi-modem-ready.sh` 与 `modem_ctl.py` 自愈的 UIM 上电等待延长至 `4 次 × 3.5s`（初始 `2.5s`），确保慢 ATR 响应的 USIM/eUICC 卡首轮即可稳定识别。
- **SIM 寿命保护、跨进程锁与双栈 DNS 完善 (`ufi-modem-ready.sh` / `modem_ctl.py` / `app.py` / `dns_ctl.py`)**：
  - `ufi-modem-ready.sh` 改为先被动轮询 `present/ready`（3 × 2s，避免对正常卡片执行无意义的断电复位），仅未就绪时才做至多 2 次 ISO 7816 上电复位。
  - `modem_ctl.py` 与 `ufi-modem-recover.sh` 共享 `/run/ufi-modem-recover.lock` 建议性文件锁（`fcntl.flock`），避免 Python 与 Shell 同时操控基带/UIM；`reset_modem(hard=False)` 改为先停 `ModemManager` 再做 `low-power` → UIM 掉电/上电 → `online` → 启动 `ModemManager`；全部 `euicc_*` 操作在 `sim_radio_disabled=True` 时安全拦截。
  - `app.py` 看门狗在遇到 `BUSY` / 恢复进行中时不累加 `_watchdog_fails`（防误重启）；`dns_ctl.py` 新增 `_get_all_wlan_ipv6()`，将本机全部 IPv6 地址（含链路本地）排除出 `lan_clients`。
  - 开启 SIM 时在 `ufi-sim-mux.sh` 后增加 `0.5s` 模拟开关稳定延时、`ufi-modem-ready.sh` 回退复位扩至 `3 × 4.0s`；`get_status()` 自愈重启 `ModemManager` 后立即检测 `/dev/wwan0qmi0`，遇 Linux 6.4 `rpmsg` 掉线直接原地升级热恢复。
- **历史版混合式 SIM 开关 (`modem_ctl.py` / `ufi-modem-recover.sh` / `ufi-modem-ready.sh`)**：
  - 实测频繁启停 `4080000.remoteproc` 会触发残留 `qmi-proxy` 与 UIM `power-down (1)` 锁存（恢复耗时 40–120s）。现改为**运行期**执行 `mmcli --disable` + `set-power-state-low` + `QMI DMS low-power`（完整 3GPP `IMSI Detach`、`CS/PS detached`、不主动切断卡槽电源）并持久化 `/etc/ufi-manager/sim-radio-off`；**断电冷启动**仍由 `ConditionPathExists` + `gpio513=1` 阻止 MPSS 启动。
  - `ufi-modem-recover.sh` 停止阶段同步清理旧 `qmi-proxy`，`ufi-modem-ready.sh` 所有 `qmicli` 均加 `timeout 6` 与 `logger` 日志；真机连续 3 轮关闭→开启实测：关闭 **`0.7–0.8s`** 达 `low-power / detached`，开启 **`5.0–5.4s`** 恢复驻网且漫游硬锁生效。

### 2026-12-21 启动故障排查

- 通电后长时间蓝白灯时，Debian 和 USB 网卡可用。ext4 已回放日志，错误计数为 0，SQLite 只读完整性和外键检查通过。没有重刷或还原原机镜像。
- 网络初始化曾同步等待排在它之后的 AdGuard Home，管理台也被阻塞。临时解除等待后，开机第 352 秒才进入管理台。`ufi-net-apply.sh` 现先刷新 dnsmasq，再以 `systemctl --no-block start` 提交 AdGuard Home 与 Avahi 启动请求。保留 AdGuard Home 的 `After=ufi-net-init.service`，启用时由 dnsmasq 设置 `port=0` 仅负责 DHCP。
- `nmcli --wait 0` 交由脚本轮询上级连接，热点进程启动失败时仍配置 USB DHCP。`ufi-net-init` 与 `ufi-modem-ready` 各限时 60 秒，网络脚本保留失败状态，管理台通过 `Wants=` 继续启动。
- `db.py` 中 SQLite WAL 默认改为 `synchronous=FULL`，高频流量统计单独保留 `NORMAL`。`modem_ctl.py` 通过 `ForwardEngine.receive_sms()` 在同一事务写入短信与转发队列，提交成功后再触发钩子和可选的卡内删除。用临时库测试第二个通道写入失败，确认事务回滚、保留调制解调器副本、恢复后可重试。没有发出测试消息。
- 真机改动的 8 个文件已按原路径备份到 `/root/ufi-before-boot-fix-20261221/`，使用同目录临时文件、校验、同步和原子重命名安装。未覆盖机内自动化说明文件。设备上的临时数据库测试通过。运行 `python -m unittest discover -s tests -v` 可执行本地回归测试，网络脚本测试需要 Bash。
- 另见外置卡槽偶发 `no-atr-received` 和 `possibly-removed`。卡槽重新供电后恢复驻网。`ufi-sim-mux.sh` 现按目标电平初始化 GPIO，重复执行时跳过已就位的引脚，避免写 `out` 将 GPIO 514 短暂拉低。真机重复执行两次，Slot 1 仍为 `present/ready`。第二个槽未接卡时可单独报错，不能据此复位第一个槽。
- **充电头冷启动验收通过**。USB 供电时先执行 `sync`，拔下换到充电头，确认内核启动编号改变。按启动单调时钟，网络初始化第 20.74 秒开始、第 22.50 秒结束，管理台第 22.54 秒、AdGuard Home 第 22.57 秒启动。第 26.58 秒确认局域网健康检查已通过。SIM 已在归属网注册，WiFi 为首选路由。ext4 恢复成功，错误计数为 0。SQLite 完整性及外键检查通过，短信、设置、转发规则及通道计数不变。浏览器按局域网 IP 显示登录页。断网上级 WiFi 回退和转发写入失败采用模拟测试。
- **局域网名称**。本次冷启动时 Avahi 因重名退让为 `ufi-2.local`。恢复到 `ufi.local` 后，Bonjour 和直接 mDNS 查询通过，Windows 常规解析仍有超时。首选路由器分配的 IPv4 地址。冷启动后补装的 `--retry-mdns-name` 在网络初始化结束约 125 秒后只重试一次，尊重自定义名称和现有应答者。已单独验证真机定时触发与模拟冲突逻辑。

- [x] **M0–M4**：资料研读、Win11 HVCI 兼容驱动修复、提取原机 EFS + MPSS `aboot`、9008 Firehose 直刷 Debian 12 + SHA-256 校验通过。
- [x] **M5 & M7**：基带固件、USB RNDIS+ADB 复合设备、SSH、`lpac v2.3.0`（隔离 `libqmi 1.36`）、`avahi-daemon` 及自研全功能 `UFI-Manager` 部署上线。
- [x] **M6**：实体 eUICC 白卡在线切卡 + 漫游防流量消耗硬锁实测通过；国内实卡 4G 拨号、双向中文长短信、多邮箱 SMTP（QQ/163/Gmail）转发、上级 WiFi 零流量转发及无 VoLTE 边界核验全部通过。
- [x] **M8（本节点完成）**：
  - [x] **无线与 4G 多频段实测诊断**：完成 `wwan0` 直连 vs `netns` NAT 转发 vs `wcn36xx` 收发基准实测与 `B1/B3/B5` 锁频实测，加入下行 DSCP 归一化与初始 EPS 承载 APN 自动同步。
  - [x] **片上 TSENS 硬件测温 + 智能动态温控**：实现 QFPROM 双点校准 5 路传感器测温与 10 秒闭环动态调频（空闲 800MHz 低温护卡 / 跑流 1GHz / 高温 400MHz 断流保护）。
  - [x] **24/7 基带看门狗 + 闪存寿命保护 + 时间戳回溯校准**：落地 `ufi-modem-recover.sh` 无重启自愈、RAM 日志免磨损、定量历史清理及 NTP+HTTP 双通道校时回填。
  - [x] **LTE 频段锁定 + USSD (`*100#`) + 网页端 Root 命令行终端**：新增第 9 标签页 `💻 命令行终端` 及 `/api/system/exec`、`/api/system/file` 远程运维接口，补齐移动端顶部主题切换与安全边距适配。
  - [x] **AI Agent 自动化小服务器框架**：预置 `/opt/ufi-automations` 事件钩子、`ufi-cli`、`ufi-auto@.service` 限额模板与开发文档 [AGENT_DEV_GUIDE.md](AGENT_DEV_GUIDE.md)。
  - [x] **后端边界修复与稳定性回归**：修复 `db.prune_and_optimize()` 事务内 WAL 检查点锁冲突（`database table is locked`）、修复冷启动卡槽 `no-atr-received` 未自动重供电握手问题、补齐 4G 基站 NITZ 原子钟离线校时（零 WiFi 零流量可用）。
  - [x] **Shadcn UI / Vercel Geist 单套统一响应式前端 + 天文日出日落自动主题 + 三层防缓存修复**：
    - 彻底移除独立的移动端底栏与独立抽屉，收敛为**唯一一套 `.sidebar` 自适应 DOM**（宽屏固定左侧 `238px`、窄屏/手机 `<= 860px` 同侧栏平滑滑出抽屉），全站 100% 单色 Lucide SVG 图标、零 Emoji、零外部框架、零 `backdrop-filter` / 高开销动画。
    - 内置 NOAA 天文太阳赤纬与时差公式实现**日出日落自动明亮/黑暗主题**（纯浏览器本地计算，零外网请求、零 GPS、零棒子 CPU 负载、不受漫游影响；采用**零周期轮询精准单次定时**，每天仅在日出/日落时刻触发一次 + 切回标签页时 `visibilitychange` 即时校核；同时声明 `color-scheme: only light`、动态 `<meta name="color-scheme">` / `<meta name="theme-color">` 与 `@media (prefers-color-scheme: dark)` 抑制安卓/三星浏览器强制深色反灰，标签页后台隐藏时暂停 8s 仪表盘轮询）。
    - 修复 `deploy_ufi_manager.py` `TarInfo.mtime=0` (`1970-01-01`) 导致的 Edge / 手机端 F5 混载旧样式缓存问题，并加固 `possibly-removed (6)` 基带 SIM 恢复与 4G 热点联网验收（实测 `wwan0` + NAT + `dnsmasq` DNS 解析与 `204` 连通性检测全通，桌面 `1440×900` 与手机 `390×844` 零 JS 报错、零溢出验收通过）。
- [x] **M9（本节点完成 — 全屋 DNS 去广告 & 多机场代理订阅清洗中心）**：
  - [x] **AdGuard Home 全屋去广告 + 防污染 DNS + 本地域名 (`dns_ctl.py` / `adguardhome.service`)**：
    - 部署原生 ARM64 **AdGuard Home v1.0.2**（`/opt/AdGuardHome/AdGuardHome`，`MemoryMax=140M`，配置 `/etc/ufi-manager/AdGuardHome.yaml`，`querylog` 纯内存 `file_enabled: false` 零闪存磨损）。
    - 与 `dnsmasq` 零冲突协同：启用 AGH 时自动在 `dnsmasq` 写 `port=0` 仅保留 DHCP，AGH 接管 `*:53`；默认加载阿里/腾讯 DoH+DoT 加密上游防 DNS 污染、`anti-AD` 主力中文规则（`103,074` 条，实测 RSS 仅 `49~55 MB`），内置 `ufi.local/ufi.lan/ufi.home` 动态重写与自定义本地域名解析；规则刷新遇墙自动调用清洗活节点代理兜底镜像。
    - 真机在上级 WiFi（局域网 IP `192.168.10.10`）实测：`ad.doubleclick.net` `1.5 ms` 拦截返回 `0.0.0.0`、`www.baidu.com` `1.8 ms` 加密解析、`ufi.local` `1.0 ms` 自动指向本机 IP。
  - [x] **多机场代理订阅聚合清洗中心 + GitHub Secret Gist 云端同步 (`sub_cleaner.py`)**：
    - 部署原生 ARM64 **Mihomo v1.19.35**（`/usr/local/bin/mihomo`），严格**按需拉起、用完即杀（待机 0 MB 内存）**，使用全局排他锁 `/tmp/ufi-heavy.lock` 与 6 槽位独立监听（`17900..17905`）避免并发冲突和 OOM，并支持 4G 蜂窝/热点模式定时任务自动静音防跑流量。
    - 完整三阶段流水线：① 多订阅拉取 + `Subscription-Userinfo` 按量/按时余量提取 + 失效域名推送告警；② Mihomo 延迟初筛；③ 参考 FlClash / `subs-check` 检测 **Gemini（兼容 64KB CSP 头精准识别地区受限 `Gem区限` vs 解锁）**、**ChatGPT**、**Claude**、**Netflix**、**Google**、**GitHub**、**YouTube**，并结合 `my.ippure.com/v1/info` + **SQLite 36h 出口 IP 纯净度缓存**标注 `宅·优 / 机·良` 等级。
    - 按 FlClash 双列卡片紧凑命名。由 `🚀 节点选择` 统一选择地区稳连组（台/美/日/狮/港中符合条件的 `fallback` 组）或任一地区的 `select` 手动组。保留局域网、国内直连。清洗结果同步至 GitHub Secret Gist 和局域网 `/sub/clean.yaml`。
    - 真机 4 机场全量实测通过：去重 `159` → 存活 `138` → Gemini 解锁 `40`（精准甄别出送中 `CHN` 的台湾住宅 IP 并移出稳连组）、ChatGPT `118`、Claude `117`、住宅 IP `14`、全部 `5` 稳连 + `8` 手动组生成成功，通过活节点自动推送 Secret Gist 成功，Mihomo 退出后整机仍有 **`231 MB`** 可用内存。
  - [x] **Shadcn UI / Vercel Geist 双新标签页集成**：新增「网络增强」分组下的 `DNS 去广告` 与 `代理订阅清洗` 两大完整管理页面（全套单色 Lucide SVG，统一响应式布局）。
- [x] **M10（本节点完成 — Bilibili 每日 65 经验 + 百度贴吧 TiebaLite 两段式全吧签到）**：
  - [x] **每日自动签到引擎 (`checkin_ctl.py`)**：
    - **百度贴吧两段式签到（参考 `zzc10086/TiebaLite` 4.0-dev 2026-12 源码）**：阶段 1 调用官方 `/c/f/forum/getforumlist` 读取一键签门槛等级与单批上限并执行 `/c/c/forum/msign` 批量一键签到；阶段 2 分页拉取全部关注吧（`/c/f/forum/like` + `newmoindex`）并对所有剩余未签贴吧按慢速随机抖动间隔（默认 2s）逐个调用 `/c/c/forum/sign`（`tiebaclient!!!` MD5 签名）补签并单次重试异常。
    - **Bilibili 每日全量 65 经验（2026 WBI + `buvid3` 防风控）**：自动先查 `/x/member/web/exp/reward` 防重复，依次完成每日登录（+5）→ 动态/热门视频观看心跳（+5）→ 分享视频（+5）→ 投币 0~5 枚（+50，可配保留底线/顺带点赞/满 Lv.6 停投）+ 可选直播签到与漫画签到。
    - **资源与调度安全**：纯 Python 零常驻内存，与代理清洗共享 `/tmp/ufi-heavy.lock` 排他锁与 4G/热点自动静音守卫，默认错峰每日 1 次（贴吧 `07:30`、B站 `07:35`），战报与 Cookie 失效自动走转发通道告警；所有 `SESSDATA` / `bili_jct` / `BDUSS` / `STOKEN` 仅存于本地数据库并自动脱敏。
  - [x] **Shadcn UI `每日自动签到` 标签页**：支持整行粘贴浏览器 `Cookie:` 自动提取或分项填写，实时进度条、日志与历史战报一键可查。
- [x] **M11（本节点完成 — 轻量级 AI Agent / Codex 终端 + 每日行情走势画图 & SGOV 除息监控 + AI 科技前沿简报）**：
  - [x] **邮件引擎 HTML + 内嵌 PNG 图表升级 (`forwarder.py`)**：`deliver_sync("smtp")` 升级支持 `MIMEMultipart("related")` + `MIMEImage` CID 内嵌图片（QQ / 163 / Gmail 原生展示不拦截）并新增 `enqueue_direct()`，在保留全部原有短信/来电规则的同时让研报与行情直达已启用 SMTP 通道。
  - [x] **纯 Python 轻量化 AI Agent (Codex 模式) + 独立 CLI (`agent_ctl.py` / `/usr/local/bin/ufi-agent`)**：
    - 零 Node.js、待机 0 MB 内存；支持 SQLite 多服务商热切换（预置 DeepSeek 官方与 ChatGPT 中转站，支持在线 `GET /models` 拉取、随时替换任意 OpenAI 兼容 API Key）。
    - 完整支持**模型选择 + 推理深度选择（`off / low / medium / high`）**，自动映射 DeepSeek `thinking` / `reasoning_effort` 与 OpenAI `reasoning_effort`（非推理模型自动降级兜底不报错）。
    - 内置 5 个安全工具（`run_shell`、`read_file`、`edit_file`、`write_file`、`list_dir`），严格继承 MSM8916 硬件安全红线，修改 `/opt/ufi-automations` 下配置自动生成 Git 快照并支持一键回滚；内置 `/compact` 上下文压缩。
    - 深度整合进 `AI Agent & 终端` 标签页（顶部三段切换：`AI Agent (Codex)` / `Raw Root Shell` / `AI 模型与 API 密钥`），同时支持 SSH 下直接运行 `ufi-agent "自然语言指令"`。
  - [x] **每日行情纯代码矢量 SVG 曲线 + 可扩展价格提醒 + SGOV 月度除息监控 (`market_ctl.py`)**：
    - 监控配置抽离为面向 AI Agent 友好的标准 JSON `/opt/ufi-automations/config/market_watch.json`（默认追踪 `QQQM`、`SPYM`、`BTC-USD`、`ETH-USD` 近 90 日日线 + `SGOV` 月度除息倒计时，预留 `below/above/pct_drop/pct_rise` 价格报警与自定义 `dividend_watch` 接口）。
    - 采用国内直连零限流多源链路：**美股/ETF 主用新浪美股日 K 接口、加密货币主用 Binance Vision 公开日 K 接口**（实测直连零 429，Yahoo + 瞬时 Mihomo 代理作后备）。
    - **零图片零开销纯代码渲染**：彻底移除 Pillow 光栅图与磁盘 PNG 写入（0 MB 额外内存、0 KB 闪存图片写入）；网页端采用纯代码交互式矢量 SVG（无限清晰度、自动适配明亮/黑暗主题、支持 `7天/30天/90天` 切换与悬停/触控十字线查价）；邮件端采用 100% 兼容 QQ/163/Gmail 的纯 HTML/CSS 精密柱顶走势图（零附件），默认每日 `08:10` 推送、每 30 分钟静默轮询报警。
  - [x] **AI 服务商「仅大陆直连」保护 (`direct_only`)**：为 `ai_providers` 增加 `direct_only` 字段（自动识别仅限大陆 IP 访问的 API 端点，严禁误走海外 Mihomo 代理），实测多模型拉取、推理强度切换与本机工具调用全通。
  - [x] **机身三色 RGB LED 智能 7 色状态指示引擎 (`system_ctl.py` / `app.py`)**：
    - 经从原厂安卓 `02root.bin`、`boot_123_ref.img` 与 `Immortal_UFI103S` 三份设备树交叉核验：`UFI103S_V02` 的真实物理三色 LED 引脚为 **Red=`GPIO 22` (`gpio534`)、Green=`GPIO 21` (`gpio533`)、Blue=`GPIO 20` (`gpio532`)**（高电平有效）；而当前 Debian 内核沿用 `uz801` DTB 将 `/sys/class/leds/*` 错绑到了空脚 GPIO 6/7/8，且未占用的 GPIO 20 默认上拉导致蓝灯长期微亮偏紫白。
    - `system_ctl.py` 现直接导出并驱动真实硬件引脚 **`gpio534` (R) / `gpio533` (G) / `gpio532` (B)**（若未来刷入 `ufi001c` DTB 占用了这三根引脚则自动回落 `/sys/class/leds/*`，并始终硬编码跳过 `mmc0::` 禁区），自由混出 **绿/青/蓝/紫/黄/红/白 + 灭** 7 色，配合零唤醒 `asyncio` 灯效协程实现常亮、快/慢闪、经典双搏心跳与 WiFi 流量闪烁。
    - 内置 9 级优先级多节奏状态机（红急闪 0.14s=高温告警[穿透夜间熄灯] → 夜间熄灯 → 黄慢闪 0.7s=无 SIM/基带自愈 → 红蓝交替 0.38s=转发待重试 → 紫脉搏双闪=AI/清洗/签到/研报运行中 → 紫常亮=漫游硬锁 → 绿常亮=上级 WiFi 健康在线 → 青常亮=4G 热点在线 → 蓝慢闪 0.9s=本地热点待机），并新增**新短信瞬时青灯三连闪**提醒与**绿灯省眼信标（每 4 秒闪 1 下）**模式；网页「极客工具箱」配备 9 组节奏试灯按钮。
  - [x] **低成本 AI 科技前沿简报 (`news_ctl.py`)**：
    - 可信信源配置于 `/opt/ufi-automations/config/news_feeds.json`（OpenAI News、Google DeepMind、Hugging Face、MIT Tech Review AI、Hacker News Top、Ars Technica AI），纯标准库 XML 解析，直连遇墙自动借瞬时 Mihomo 代理批量拉取（6/6 源全通）。
    - 支持 `今日 (24h)` / `近三天 (72h)` 窗口切换与极简去重压缩（实测近 3 天精选 18 条仅耗 **`1,499 in / 843 out` tokens**），默认调用低价 DeepSeek 模型并可随时在网页一键切换任意服务商/API Key，每日 `08:15` 自动发送中文前瞻 HTML 简报至邮箱。
  - [x] **端到端实测与双端视觉验收**：`ufi-agent`（`deepseek-flash` & `deepseek-v4-pro effort=low` & `gpt-6.3-astra`）、每日行情纯代码邮件、近 3 天 AI 前沿简报邮件全部真机实测通过并真实送达邮箱；桌面 `1440×900` 与手机 `390×844` 零 JS/HTTP 报错、零溢出验收通过；全功能常驻后整机仍有 **`~192 MB`** 可用内存、`2.2 GB` 可用闪存。
- [x] **M12（本节点完成 — 仪表盘任务预告/进程管理 + 开源全套文档 + 自动化 GitHub 发版流）**：
  - [x] **仪表盘未来定时脚本预告 + 实时服务/进程管理器 (`system_ctl.py` / `app.py` / `index.html` / `app.js`)**：支持查看未来 `12h / 24h / 48h` 按时间倒计时排序的计划脚本队列（含蜂窝静音标注），以及核心 systemd/守护服务一键安全重启/启停、按需引擎实时状态与 Top 12 内存/CPU 进程视图。
  - [x] **全套开源级文档**：撰写 [README.md](README.md)、[USER_MANUAL.md](USER_MANUAL.md)、[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)、[CHANGELOG.md](CHANGELOG.md)、[LICENSE](LICENSE)，并将本交接文档个人敏感信息（IMEI/WiFi名/本地路径）脱敏。
  - [x] **自动化零泄密发版工具链**：新增 [scripts/release.py](scripts/release.py) 与 GitHub Actions [.github/workflows/release.yml](.github/workflows/release.yml)；公开仓库严格只通过脱敏孤儿分支 `main` 发布（绝不推送含早期私有记录的旧 `master` 分支），推 `v*` 标签自动校验并构建发布 `ufi-manager-vX.Y.Z.tar.gz` GitHub Release。
  - [x] **M12.1 (`v1.1.0`–`v1.1.2`) — B 站多账号签到 + 本地零负载自动截图画廊 + 全套中英双语文档与交接规范**：
    - `db.py` / `checkin_ctl.py` / `static/{index.html,app.js}` 新增 `bili_extra_accounts` 多账号支持（主账号 + 任意数量附加小号依次完成每日 65 经验 + 漫画/直播签到，凭据独立脱敏保存，已在真机完成双账号 65/65 实测通过）。
    - 新增电脑本地零设备负载截图引擎 [`scripts/gen_docs_screenshots.py`](scripts/gen_docs_screenshots.py)（纯 Python 标准库 Mock Server + CDP 协议直驱 Edge/Chrome Headless，零第三方依赖，内置短语 + 通用关键词正则双层脱敏），15 秒内自动渲染全 13 模块的 **桌面横屏 (`1440×900`, 16 张含明亮/黑暗主题)** + **手机竖屏 (`390×844`, 13 张)** 共 29 张 100% 脱敏示例截图写入 `docs/screenshots/{desktop,mobile}/`，并无缝集成至 `scripts/release.py`。
    - 全面重构中英双语文档体系：英文默认主页 [README.md](README.md) + 中文主页 [README_zh.md](README_zh.md) + `docs/en/*.md` 全部英文子文档（采用紧凑无横向滚动条的代码块架构图、中性专业技术措辞、共享中文界面示例截图，不增加设备端 eMMC 负担）。

---

### 2026-12-22 清洗订阅统一选点

- 原先八条 AI 规则优先匹配独立选择器，后者默认取排在首位的地区。现在 `sub_cleaner.py` 的 `_build_routing()` 只生成一个主选择器。内置规则依次匹配 `GEOSITE,private`、`GEOSITE,cn` 和 `GEOIP,CN` 直连，最后为 `MATCH,🚀 节点选择`。自定义规则在输出时统一代理目标，保留直连和拦截。数据库原文、节点检测、评分、地区分组和调度保持不变。
- 维护已有部署时，先备份机内生成器、管理页和两端订阅，核验后再更新 `sub_cleaner.py`、`static/index.html` 并重启管理服务。已有订阅需更新或重新清洗。客户端刷新后在规则模式选组并重新连接。详见[使用手册第 9 节](USER_MANUAL.md)。
- 真机验证了定时清洗、Mihomo 配置检查及本地和 Gist 原始文件的一致性。在仅有回环接口的隔离网络中，保留实际规则和分组，将节点替换为模拟出口。美国稳连、日本手动的两个不同选项各测 9 个域名，27 次均命中预期出口。该测试验证路由选择，未核实服务商的物理出口位置。回归测试见 `tests/test_sub_cleaner.py`。

### 2026-12-21 再接电脑与 v1.1.3 验收

| 验收阶段 | 结果 |
|---|---|
| 从充电头接回电脑，自然冷启动 | 网络初始化在第 18.73 秒结束，管理程序、AdGuard Home 分别于第 18.76、18.79 秒启动。Avahi 使用 `ufi.local`，第 148 秒延迟检查成功退出。 |
| USB 复合设备 | 发现原配置在 RNDIS 已链接时写地址，内核返回 EBUSY。临时未绑定的 configfs 测试复现后清理。独立脚本先停用控制器，再解除链接、设置地址、恢复链接、加入 ADB。处理旧 FunctionFS 挂载，等待 ADB 端点并在拉起网卡前确认实际设备 MAC。保留已验证的 WiFi SSH 作为后备，重复挂接后电脑均取得 `192.168.69.10`。 |
| 短信可靠性 | 先用模拟用例复现分段短信提前处理、RTC 回拨及跨卡误判。仅处理 `received`。去重开启时，优先按 SIM、发件人、内容及有效短信时间识别重读，无可靠时间时限制本机时间窗口两端。 |
| 最终整机正常重启 | 无待发任务，执行同步后重启。确认新启动标识，网络初始化第 22.62–24.40 秒，管理程序第 24.42 秒，AdGuard Home 第 24.45 秒，约 29 秒确认 USB 和 LAN 健康接口均可访问。外置 Slot 1 就绪、LTE 归属网、WiFi 优先、绿色引脚有效。ext4 错误数为 0，SQLite 完整性及外键通过，短信、设置、规则及通道数量不变。 |

**验收范围**。真机临时目录中运行 16 个启动、USB 和短信测试。电脑另测部署校验及发布工具，共 20 项。断开上级 WiFi、卡内重读、转发失败和上传中断均使用模拟数据或命令。没有主动发送真实测试短信。核对 31 个部署目标，30 个文件一致，机内自定义自动化 README 保留。USB 与 LAN 的首页、CSS、JS、健康检查、普通 DNS 和直接 mDNS 均正常。Bonjour 能发现两个地址，Windows 常规解析偶尔超时，优先用 IP。不要按绿灯判断写入是否结束。

**恢复与接手**。先看[故障排查](FLASH_AND_RECOVERY.md)，再用 `python -m unittest discover -s tests -v` 和 `python scripts/release.py --check --history` 验证。机内原件分开保存在 `/root/ufi-before-boot-fix-20261221/`、`/root/ufi-before-rndis-20261221/`、`/root/ufi-before-sms-replay-20261221/` 和 `/root/ufi-before-unit-perms-20261221/`。原镜像启动脚本与配置权限已收紧，具体服务单元校验通过。原开发机另有 Git 忽略的 `build/handover-20261221/操作记录.md`，含过程、校验、恢复说明和 GitHub 核对记录。该目录只供本机使用，不得公开。

### 发布隐私与兼容性

个人规则只存于 Git 忽略的 `build/keys/release_private_patterns.json`。清理了公开 main 与四个早期版本标签的规则原文和个人提交邮箱。保留版本名、应用代码及原安装附件。旧提交与标签对象编号已变化，请重新克隆，切勿将旧历史合并回来。已下载的源码、缓存、旧提交链接可能继续存在。曾经公开的凭据应在对应服务轮换。检查器无法替代人工复核，尤其是图片及未配置规则的内容。

## 5. 核心文件清单

- [README.md](README.md) / [README_zh.md](README_zh.md) — 英文默认与中文项目主页（含语言切换、紧凑架构图、29 张全界面画廊与发版流）
- [USER_MANUAL.md](USER_MANUAL.md) / [docs/en/USER_MANUAL.md](docs/en/USER_MANUAL.md) — 13 模块详细操作手册与 LED 状态说明（中/英）
- [FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md) / [docs/en/FLASH_AND_RECOVERY.md](docs/en/FLASH_AND_RECOVERY.md) — 9008 / Fastboot 刷机、Win11 HVCI 驱动与救砖指南（中/英）
- [HANDOVER.md](HANDOVER.md) / [docs/en/HANDOVER.md](docs/en/HANDOVER.md) — 全局交接、硬件档案与内核避坑主文档（中/英）
- [AGENT_DEV_GUIDE.md](AGENT_DEV_GUIDE.md) / [docs/en/AGENT_DEV_GUIDE.md](docs/en/AGENT_DEV_GUIDE.md) — 面向 Codex / AI Agent 的无线 HTTP 运维 API 与 `/opt/ufi-automations` 二次开发规范（中/英）
- [VERSION](VERSION) / [CHANGELOG.md](CHANGELOG.md) / [docs/en/CHANGELOG.md](docs/en/CHANGELOG.md) / [LICENSE](LICENSE) / [.github/workflows/release.yml](.github/workflows/release.yml) — 版本号、双语变更日志、MIT 协议与 GitHub Actions 自动发版流
- `scripts/` — 宿主机工具链（`deploy_ufi_manager.py`、`gen_docs_screenshots.py`、`release.py`、`ufi_adb.py`、`usb_ssh.ps1`、`flash_debian_9008.py`、`prepare_debian_flash.py`、`provision_step1_base.py`、`fix_win11_usb_drivers.ps1`）
- `docs/screenshots/{desktop,mobile}/` — 由 `scripts/gen_docs_screenshots.py` 自动生成的 29 张零隐私横竖屏示例截图
- `ufi-manager/` — 自研全功能 Web 控制中心源码：
  - `app.py`、`db.py`、`system_ctl.py`、`modem_ctl.py`、`wifi_ctl.py`、`forwarder.py`、`dns_ctl.py`、`sub_cleaner.py`、`checkin_ctl.py`、`agent_ctl.py`、`market_ctl.py`、`news_ctl.py`
  - `static/{index.html,style.css,app.js,i18n.js}`（Shadcn UI / Vercel Geist 单套统一响应式 13 模块 SPA，单色 Lucide SVG 图标 + 纯前端 `中文 / EN` 实时切换 + 日出日落自动主题）
  - `scripts/{ufi-boot-init.sh,ufi-net-apply.sh,ufi-sim-mux.sh,ufi-modem-ready.sh,ufi-modem-recover.sh,ufi-cli,ufi-agent}`
  - `systemd/{ufi-sim-mux.service,ufi-modem-ready.service,ufi-net-init.service,ufi-manager.service,ufi-auto@.service,adguardhome.service}`
  - `automations/{README.md,00-example.py.sample}`

---

## 6. 后续 AI Agent 接手、前端改动与自动发版铁律（免提醒必读）

> **给后续接手 Agent（Codex / Claude Code / Antigravity 等）的强制操作约定**：
> 1. **分支与保密底线**：
>    - 公开仓库为 `https://github.com/oukai0529/ufi410-linux-console`，**永远只在干净分支 `main` 上开发、提交和发布**；**严禁推送本地旧 `master` 分支**。
>    - 任何真实 API Key、Cookie、邮箱授权码、手机号、IMEI/EID、WiFi 密码、机场链接或 `build/keys/github_repo_token.txt` 严禁进入 Git。
> 2. **文档双语同步、前端双语切换、中性措辞与架构图规范**：
>    - 设备端 Web 界面内置纯前端轻量级 **`中文 / EN`** 实时切换开关（`static/i18n.js`，默认 `zh`，`localStorage` 持久化，中文模式下断开 `MutationObserver` 零开销），无需改写后端 Python 字符串；新增或修改中文 UI 文案时，同步补充 `static/i18n.js` 对应词条。
>    - 公开文档始终保持中英双语同步：默认主页为英文 [README.md](README.md)（引用 `docs/screenshots/en/` 下的 29 张英文示例截图），中文主页为 [README_zh.md](README_zh.md)（引用 `docs/screenshots/` 下的 29 张中文示例截图）。
>    - 所有公开文档及新增前端提示文案一律使用**中性专业技术措辞**（禁止写入特定海外运营商名称、个人所在地/生活习惯、私有中转站域名等个人线索）。
>    - README 架构图保持**紧凑无右边框代码块（≤ 71 列）**，不使用占满多屏的大块 Mermaid。
> 3. **修改管理界面或新增接口时的截图生成器同步义务 (`scripts/gen_docs_screenshots.py`)**：
>    - 截图脚本全程在电脑本地运行双语 Mock API（`zh` + `en`，零设备负载、零真实隐私），自动生成 **58 张截图**（29 中文 + 29 英文）并内置**短语 + 通用关键词正则双层脱敏 (`sanitize_demo_text()`)** 及英文页 CJK 泄漏自动审计。
>    - **若新增了后端 `/api/...` 接口**：务必顺手在 `gen_docs_screenshots.py` 的 `build_demo_api_payloads(lang)` 中为中英两套模式补充 100% 虚构脱敏示例数据。
>    - **若新增了第 14+ 个一级侧边栏页面**：务必同步将其加入 `gen_docs_screenshots.py` 的横屏/竖屏截图清单，并补充至 `README.md` 与 `README_zh.md` 的画廊表格中。
> 4. **标准真机验收与一键发版流（中英双语 Commit/Release）**：
>    - 改动设备端代码后，先运行 `python scripts/deploy_ufi_manager.py` 部署到 410 设备实测通过；
>    - 确认在 `main` 分支后，使用**中英双语摘要**一键发布新版本：
>      ```bash
>      python scripts/release.py --bump patch --notes "<EN summary> / <中文摘要>" --push
>      # 或次版本更新用 --bump minor；纯后端/纯文档未改动界面且截图无需刷新时可加 --skip-screenshots
>      ```
>    - 脚本会自动在电脑本地刷新 29 张脱敏截图、执行双轮防泄密与 2 MB 文件体检、递增 `VERSION` 并同时更新中英文两份 `CHANGELOG.md`、以中英双语 Commit Message 提交并打 `vX.Y.Z` 标签、自动读取本地 `build/keys/github_repo_token.txt` 推送至 GitHub 触发 Actions 发布正式 Release。
