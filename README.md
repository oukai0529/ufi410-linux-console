# UFI-410 Linux Console (`UFI-Manager`)

> 把一张几十块钱的**高通骁龙 410 (MSM8916) 4G 随身 WiFi 棒子**，打造成一台 24/7 超低功耗、带 13 模块 Shadcn UI 控制台的 **Debian 12 个人全能通信中枢 + 家庭去广告 DNS + 多机场代理清洗器 + 自动化微服务 + 本地 Codex AI Agent 终端**。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-MSM8916%20Debian%2012%20ARM64-black)](#硬件支持与客观局限)
[![Web UI](https://img.shields.io/badge/UI-Shadcn%20%2F%20Vercel%20Geist%20(Zero%20CDN)-10b981)](#核心功能全景-13-大模块)

---

## 文档导航（按需直达）

| 文档 | 面向读者与核心内容 |
|---|---|
| **[README.md](README.md)**（本页） | 项目总览、架构图、13 大核心功能、硬件边界与局限、快速上手、v1.1+ 自动发版流程 |
| **[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)** | **从零刷机与救砖全指南**：拿到同款/类似 410 棒子如何备份 EFS、解决 Win11 HVCI 驱动拦截、9008 Firehose / Fastboot 直刷 Debian 12、恢复基带、一键部署与变砖急救 |
| **[USER_MANUAL.md](USER_MANUAL.md)** | **全功能详细使用手册**：逐页讲解全部 13 个管理界面、保号防漫游、eUICC 切卡、多邮箱转发、AdGuard Home、代理清洗与 Gist 同步、B站/贴吧签到、纯矢量 SVG 行情与 SGOV 除息、AI 前沿简报、Codex AI Agent 与 7 色 RGB LED |
| **[AGENT_DEV_GUIDE.md](AGENT_DEV_GUIDE.md)** | **AI Agent (Codex / Claude Code / Antigravity) 二次开发规范**：无线 HTTP 运维 API、`/opt/ufi-automations` 插件/钩子/服务框架、全局串行锁、内存/闪存开发红线 |
| **[HANDOVER.md](HANDOVER.md)** | **项目深度技术交接档案与硬件踩坑记录**：完整记录所有已攻克的 MSM8916 Linux 6.4 内核暗坑与硬件禁区（严禁回退） |
| **[CHANGELOG.md](CHANGELOG.md)** | 版本发布历史与变更记录 |

---

## 系统架构一览

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│           Qualcomm Snapdragon 410 (MSM8916 · 4×A53 · 512MB RAM · 4GB eMMC)   │
│           Debian 12 Bookworm (aarch64 · Linux 6.4 · noatime + volatile log)  │
├──────────────────────────────────────────────────────────────────────────────┤
│  Web Console & API (ufi-manager · aiohttp · Port 80 · ~48–65 MB RSS)         │
│  ├─ Shadcn UI / Vercel Geist 单套响应式 SPA（零外部框架/CDN，日出日落自动主题） │
│  ├─ 蜂窝通信：ModemManager + QMI + lpac v2.3.0 (eUICC) + 漫游防扣费硬锁       │
│  ├─ 智能转发：SMTP(HTML+CID) / Webhook / Bark / PushPlus / Telegram / 飞书    │
│  ├─ 无线网络：智能 STA 上级联网 + 16s 自动 AP 回退 + Reset 键 2 秒强开热点     │
│  ├─ 网络增强：AdGuard Home (Port 53, 10万规则) + 按需 Mihomo 订阅清洗 (0MB待机)│
│  ├─ 自动化中枢：B站65经验 + 贴吧全吧签到 + 纯矢量SVG行情/SGOV除息 + AI科技简报  │
│  ├─ 轻量级 AI Agent (Codex 模式)：多模型/推理深度热换 + 5安全工具 + Git快照回滚│
│  └─ 硬件守护：TSENS 5路真测温 + 24/7 MPSS 掉线热自愈 + 7色数字 RGB LED 状态机 │
└──────────────────────────────────────────────────────────────────────────────┘
       ▲ USB RNDIS 免驱 (192.168.69.1, 不抢电脑上网) + 原生 WinUSB ADB
       ▲ 局域网 STA / mDNS (http://ufi.local) 或 独立热点 (192.168.68.1)
```

---

## 核心功能全景（13 大模块）

1. **仪表盘 (`Dashboard`)**：实时信号 RSRP/SINR/频段、月流量、5 路片上 TSENS 硬件温度、内存/ZRAM/闪存水位、**未来 12h/24h/48h 定时脚本预告队列**、**核心服务与 Top 进程管理器**（支持安全启停/重启）。
2. **移动网络 & 流量监控**：**漫游防扣费硬锁**（海外保号卡如英国 giffgaff / 港卡在内地漫游零流量偷跑 + 永久禁流 ICCID 黑名单）、LTE FDD B1/B3/B5 频段锁定、运营商手动扫描注册、APN 预设一键切换、USSD (`*100#`) 查询余额、分卡日/月流量统计与限额自动断流。
3. **短信收发中心**：双向中文长短信收发（网页端直接编辑发短信）、SQLite 持久化去重、收件后自动清理 SIM 卡缓存防止卡满拒收。
4. **来电拦截 & 记录**：自动拒接来电并记录来电号码推送转发（完整说明无 VoLTE 固件限制与运营商漏接短信补救方案）。
5. **eUICC / eSIM 白卡管理**：内置隔离编译的 `lpac v2.3.0` + `libqmi 1.36`，无需手机即可在网页端读取标准 SGP.22 eUICC 白卡 EID、Profile 列表并一键切换激活 eSIM 配置。
6. **智能转发引擎（参考短信转发器）**：支持多邮箱 **SMTP**（SSL 465 / STARTTLS 587，原生兼容 QQ / 163 / Gmail，支持富文本 HTML）、自定义 Webhook、PushPlus、Bark、Telegram、飞书、钉钉、ServerChan；内置关键词正则过滤与 SQLite 离线指数退避重试队列。
7. **WiFi 热点 & 上级联网**：主线单射频智能调度——插插座时自动连入家里/宿舍 WiFi 零流量转发（`http://ufi.local`）；找不到 WiFi 时 16 秒自动切回管理热点 `UFI-410-Manager`（`192.168.68.1`）；任何时刻长按机身 Reset 键 2 秒可强制拉起热点救场。
8. **DNS 去广告 & 防污染中心**：原生 ARM64 **AdGuard Home** 接管 53 端口（与 `dnsmasq` DHCP 零冲突），默认加载 10 万+ 条 `anti-AD` 规则 + 阿里/腾讯 DoH/DoT 防 DNS 污染、纯内存查询日志零闪存磨损、支持本地域名重写与遇墙自动借代理节点更新规则。
9. **多机场代理订阅清洗中心**：原生 ARM64 **Mihomo** 严格按需拉起、用完即杀（**待机 0 MB 内存**），支持多订阅聚合解析剩余流量/到期日、连通性测速、Gemini / ChatGPT / Claude / Netflix / GitHub 解锁检测、出口 IP 住宅纯净度 36h SQLite 缓存、防封号粘性 `type: fallback` 分组，自动借测通活节点推送至私有 GitHub Secret Gist 并开放局域网 `/sub/clean.yaml`。
10. **每日自动签到（Bilibili & 百度贴吧）**：B 站 2026 WBI + `buvid3` 每日 65 经验 + 漫画签到；百度贴吧参考 `TiebaLite` 两段式签到（官方 `msign` 一键签 + 慢速逐吧补签全部关注吧），每日错峰运行并推送战报与 Cookie 失效告警。
11. **每日行情纯矢量曲线 & AI 科技前沿简报**：
    - **行情与除息监控**：国内直连零限流多数据源（美股/ETF 主用新浪美股、加密货币主用 Binance Vision，Yahoo + 代理作兜底），默认追踪 `QQQM`、`SPYM`、`BTC-USD`、`ETH-USD` 与 **`SGOV` 月度除息日倒计时**；网页端采用 **100% 纯代码交互式矢量 SVG**（`7天/30天/90天` 切换 + 悬停查价，零图片开销），邮件端采用全邮箱兼容的纯 HTML/CSS 精密走势图；全部标的与价格报警存放在 `/opt/ufi-automations/config/market_watch.json`，随时用 AI Agent 增删。
    - **AI 科技前沿简报**：采集 OpenAI、Google DeepMind、Hugging Face、MIT Tech Review AI、Hacker News、Ars Technica 等权威信源（遇墙自动借瞬时代理），去重裁剪后用低成本可热换 LLM（默认 DeepSeek，每次约 1.5k tokens）生成今日（24h）或近三天（72h）中文前瞻简报直推邮箱。
12. **轻量级 AI Agent (`Codex` 模式) & 远程 Root 终端**：纯 Python 零 Node.js（待机 0 MB），内置网页终端三段切换（`AI Agent` / `Raw Root Shell` / `AI 模型与 API 密钥`）与独立 SSH 命令 `ufi-agent`；支持多服务商 API Key 热换、**仅大陆直连保护 (`direct_only`)**、模型与推理深度选择（`off/low/medium/high`）、5 个安全本机工具、`/compact` 压缩与 `/opt/ufi-automations` 自动 Git 快照回滚。
13. **极客工具箱 & 7 色智能 RGB LED**：TSENS 闭环动态温控、24/7 基带看门狗自愈、闪存寿命保护、AT 指令台、一键 Fastboot 救砖、以及直驱 `UFI103S_V02` 真实物理三色 LED 引脚（GPIO 22/21/20）的 **9 级优先级多节奏灯效状态机**（含夜间防光污染熄灯与新短信瞬时青灯三连闪）。

---

## 硬件支持与客观局限（刷机前必读）

### 已验证兼容硬件
| 主板型号 | 芯片 / 内存 / 存储 | 适配状态 | 备注 |
|---|---|---|---|
| **`UFI103S_V02`**（核心主力验证机） | MSM8916 / 512MB / 4GB | **100% 全功能实测** | SIM MUX `GPIO 0-3` (`gpio514=1` 切外置槽)，RGB LED `GPIO 22/21/20` (`gpio534/533/532`) |
| **`UFI001C` (`thwc,ufi001c`)** | MSM8916 / 512MB / 4GB | **高度兼容** | 与 `UFI103S_V02` 电路引脚高度一致，`system_ctl.py` 自动兼容 sysfs LED 回落 |
| **`UZ801` / 同类 OpenStick 410 棒子** | MSM8916 / 512MB / 4GB | **软件完全通用** | 仅需按主板调整 `ufi-sim-mux.sh` 切卡 GPIO 与 LED 引脚映射 |

### 诚实的硬件客观局限（不是软件 Bug！）
1. **无 VoLTE / IMS 语音固件**：电信定制射频固件 `UFI103_CT` 仅支持传统 2G/3G CSFB 电路域语音。国内运营商现网普遍已退网 2G/3G 或关闭纯 4G 卡的 CSFB，因此插纯 4G/5G 手机卡时无法收到芯片级来电信令（仅支持 2G/3G 漫游网络的卡仍可触发自动拒接与记录）。
2. **4G 频段与天线物理限制**：`UFI103S_V02` 仅含 FDD **`B1 (2100) / B3 (1800) / B5 (850)`** 射频前端且为**单天线 1×1 SISO**（无移动大容量 TDD B38–B41 滤波器，无载波聚合）。实测无拥塞时段下行约 `16~22 Mbps`、上行可达 `30 Mbps`；晚高峰若仅驻留单载波 FDD B3 可能出现下行拥塞、上行飞快的非对称现象。
3. **单射频 2.4GHz WiFi (`WCN3620`)**：Linux 主线 `wcn36xx` 驱动不支持单芯片同时开启热点 (AP) 与连接上级 WiFi (STA)，因此采用**智能 STA + 16 秒自动 AP 回退 + Reset 键 2 秒急救**方案。
4. **无电池（断电丢 RTC 时钟）**：已通过 **NTP + HTTP Date + 4G 基站 NITZ 原子钟** 三通道自动校时，并自动回溯校准开机早期 `1970` 时间戳。
5. **数字开关型三色 LED**：RGB 三灯珠接在普通数字 GPIO 上，仅支持 0/1 开关（7 色混光 + 快慢闪/脉搏双闪/红蓝交替），不支持硬件 PWM 无级亮度渐变。
6. **三大绝对硬件红线（严禁触碰）**：
   - 严禁读写 `/sys/class/leds/mmc0::/*`（在 Linux 6.4 MSM8916 下会触发**瞬间内核 Panic 重启**）。
   - 严禁读取 QFPROM 安全区 `0x0005c000+0x00..0xBF`（越界触发 TrustZone XPU 硬件复位；测温代码严格只读 `0xD0..0xD7` 与 `0xEF`）。
   - 严禁全量读取 `/sys/kernel/debug/regmap/0-00/registers`（会误触 PM8916 PON/WDOG 寄存器触发复位）。

---

## 快速开始

### 1. 全新 410 棒子从零刷机
请严格按照 **[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)** 操作（务必先备份你的 `modemst1` / `modemst2` / `fsg` EFS 基带分区！）。

### 2. 已刷入 Debian 12 的棒子一键部署 / 升级 `UFI-Manager`
将棒子通过 USB 插入电脑（确认 `192.168.69.1` SSH 连通后）：
```bash
# 1. 克隆仓库
git clone https://github.com/oukai0529/ufi410-linux-console.git
cd ufi410-linux-console

# 2. 按需在 scripts/deploy_ufi_manager.py 中确认你的 SSH 私钥路径与主机 IP
# 3. 一键打包流式部署并自动重启服务（自动处理 Windows CRLF -> LF 换行符与防浏览器缓存）
python scripts/deploy_ufi_manager.py
```
部署完成后，浏览器打开 `http://192.168.69.1`（USB）或 `http://ufi.local`（局域网），默认账号 **`admin`** / 密码 **`admin123`**（首次登录后请立即在「极客工具箱」修改密码）。

---

## 面向个人与 AI Agent 的自动化发版流程（v1.1+ 一键更新 GitHub）

本仓库内置了安全自动发版工具 **[scripts/release.py](scripts/release.py)** 与 GitHub Actions **[.github/workflows/release.yml](.github/workflows/release.yml)**。后续无论是你自己还是让 Codex / Claude Code / Antigravity 在本地改完功能想发布 `v1.1.0`、`v1.1.1`，只需一条命令：

```bash
# 仅做零敏感信息与大文件体检（不提交不推送）
python scripts/release.py --check

# 自动将版本号从 1.0.0 升级到 1.1.0、更新 CHANGELOG、打 tag 并推送 GitHub 触发自动发版！
python scripts/release.py --bump minor --notes "新增 XXX 功能并优化 YYY" --push

# 或指定精确版本号
python scripts/release.py v1.2.0 --notes "重磅更新说明" --push
```

> **安全保障**：`scripts/release.py` 每次提交/推送前会自动扫描全部追踪文件，只要检测到任何 API Key、Cookie、邮箱授权码、个人手机号/IMEI、机场订阅链接、私钥或超过 2 MB 的二进制文件，会**强制中止推送**，绝不污染公开仓库。推送 `v*` 标签后，GitHub Actions 会自动编译校验、打包 `ufi-manager-vX.Y.Z.tar.gz` 与 `SHA256SUMS.txt` 并发布正式 **GitHub Release**。

---

## 项目目录结构

```text
├── README.md                         # 项目总览与快速入口
├── USER_MANUAL.md                    # 13 模块全功能保姆级使用手册
├── FLASH_AND_RECOVERY.md             # 9008 / Fastboot 刷机、Win11 驱动与救砖指南
├── AGENT_DEV_GUIDE.md                # AI Agent 二次开发与 /opt/ufi-automations 规范
├── HANDOVER.md                       # 硬件档案、内核避坑与断点交接文档
├── VERSION / CHANGELOG.md / LICENSE  # 版本号、变更日志与 MIT 开源协议
├── .github/workflows/release.yml     # GitHub Actions 自动打包与 Release 发布流
├── scripts/
│   ├── deploy_ufi_manager.py         # 单流 tar-over-SSH 一键热部署脚本
│   ├── release.py                    # 一键防泄密审计 + 升版本 + 自动发版脚本
│   ├── fix_win11_usb_drivers.ps1     # Win11 内存完整性 (HVCI) 兼容 USB 驱动修复
│   ├── ufi_adb.py                    # 绕过宿主机 TUN/防火墙的纯 Python WinUSB ADB 客户端
│   ├── flash_debian_9008.py          # 9008 EDL Firehose 命令行直刷工具
│   ├── flash_debian_fastboot.py      # Fastboot 刷机脚本
│   ├── prepare_debian_flash.py       # OpenStick 镜像解包与原机 EFS/aboot 融合脚本
│   ├── provision_step1_base.py       # 首启系统基础配置（RNDIS/SSH/lpac/Avahi）
│   └── usb_ssh.ps1                   # USB 免密快捷 SSH 脚本
└── ufi-manager/                      # 棒子端核心控制中心（Python 3.11 + aiohttp + SQLite）
    ├── app.py                        # Web 服务、REST API、后台守护与定时调度器
    ├── db.py                         # WAL 模式 SQLite 持久化、脱敏导出与免磨损裁剪
    ├── system_ctl.py                 # TSENS 硬件测温、温控调频、7色 RGB LED、进程/服务管理
    ├── modem_ctl.py                  # ModemManager/QMI 基带、漫游硬锁、频段锁定、eUICC lpac
    ├── wifi_ctl.py                   # AP/STA 切换、wcn36xx 调优、DHCP 客户端读取
    ├── forwarder.py                  # 多通道转发引擎（支持 HTML+CID 邮件与指数退避重试）
    ├── dns_ctl.py                    # AdGuard Home 控制、防污染上游、本地域名与代理镜像更新
    ├── sub_cleaner.py                # 按需 Mihomo 多机场清洗、解锁/IP纯净度探测与 Gist 同步
    ├── checkin_ctl.py                # Bilibili 65 经验 (WBI) + 百度贴吧两段式全吧签到
    ├── agent_ctl.py                  # 轻量级 Codex 风格多模型 AI Agent 与服务商管理
    ├── market_ctl.py                 # 新浪+Binance 零限流行情、纯HTML邮件图表与 SGOV 除息引擎
    ├── news_ctl.py                   # 权威 AI 科技 RSS 采集（代理兜底）与低成本 LLM 简报
    ├── scripts/                      # 机内启动脚本、SIM 切卡、基带热恢复、`ufi-cli`、`ufi-agent`
    ├── systemd/                      # 全部 systemd 守护单元与 `ufi-auto@.service` 沙箱模板
    ├── automations/                  # `/opt/ufi-automations` 示例钩子与说明
    └── static/                       # Shadcn UI / Vercel Geist 单套统一响应式前端 SPA
```

## 开源致谢
本项目站在诸多优秀开源社区项目的肩膀之上，特此致谢：OpenStick / `msm8916-mainline`、`bkerler/edl`、`estkme-group/lpac`、AdGuard Home、Mihomo (`MetaCubeX`)、`zzc10086/TiebaLite`、FlClash 与 Shadcn UI / Vercel Geist 设计语言。
