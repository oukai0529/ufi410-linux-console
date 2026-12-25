<div align="center">

# UFI-410 Linux Console (`UFI-Manager`)

[English](README.md) | **简体中文**

**面向高通骁龙 410 (`MSM8916`) 4G USB 无线终端的 Debian 12 嵌入式控制中枢：集 Shadcn UI 控制台、漫游防扣费通信与 eUICC 管理、AdGuard Home 去广告 DNS、按需 Mihomo 代理清洗、多账号自动化任务与轻量级 Codex AI Agent 终端于一体。**

[![GitHub Release](https://img.shields.io/github/v/release/oukai0529/ufi410-linux-console?style=flat-square&color=10b981&label=Release)](https://github.com/oukai0529/ufi410-linux-console/releases)
[![Release CI](https://img.shields.io/github/actions/workflow/status/oukai0529/ufi410-linux-console/release.yml?style=flat-square&label=Auto%20Release)](https://github.com/oukai0529/ufi410-linux-console/actions/workflows/release.yml)
[![Platform](https://img.shields.io/badge/Platform-MSM8916%20Debian%2012%20ARM64-18181b?style=flat-square)](#硬件兼容与已知局限刷机前必读)
[![Web UI](https://img.shields.io/badge/UI-Shadcn%20%2F%20Geist%20(EN%20%2F%20%E4%B8%AD%E6%96%87)-2563eb?style=flat-square)](#界面实机画廊横屏--竖屏全-13-模块)
[![Footprint](https://img.shields.io/badge/RAM%20RSS-~50%20MB%20Idle-f59e0b?style=flat-square)](#系统架构一览)
[![License: MIT](https://img.shields.io/badge/License-MIT-6366f1?style=flat-square)](LICENSE)

<p>
  <a href="#界面实机画廊横屏--竖屏全-13-模块">界面画廊</a> ·
  <a href="#系统架构一览">系统架构</a> ·
  <a href="#核心功能全景13-大模块">13 大模块</a> ·
  <a href="#硬件兼容与已知局限刷机前必读">硬件边界</a> ·
  <a href="#快速开始">快速部署</a> ·
  <a href="#本地自动截图与一键发版流">自动发版流</a> ·
  <a href="USER_MANUAL.md">完整手册</a> ·
  <a href="FLASH_AND_RECOVERY.md">刷机救砖</a>
</p>

<br />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/desktop/01_dash.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/desktop/00_hero_light.png">
  <img alt="UFI-410 Linux Console Dashboard" src="docs/screenshots/desktop/01_dash.png" width="96%">
</picture>

<p><sub>单套 <b>Shadcn UI / Vercel Geist</b> 响应式界面（零外部框架与 CDN），内置纯前端轻量级 <b>中文 / EN</b> 一键切换（`static/i18n.js`，设备零额外开销）及随日出日落自动切换明亮/黑暗主题；上方截图由本仓库脱敏演示生成器在电脑本地渲染，不含任何个人隐私信息。</sub></p>

</div>

---

## 文档导航（中英双语）

| 中文文档 | English Docs | 核心内容 |
|---|---|---|
| **[README_zh.md](README_zh.md)**（本页） | **[README.md](README.md)** | 项目总览、架构一览、13 模块横竖屏画廊、硬件规格与已知局限、快速部署与自动发版流 |
| **[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)** | **[docs/en/FLASH_AND_RECOVERY.md](docs/en/FLASH_AND_RECOVERY.md)** | 从零刷机与救砖指南：原机 EFS 备份、Win11 HVCI 驱动配置、9008 / Fastboot 刷入 Debian 12 与基带恢复 |
| **[USER_MANUAL.md](USER_MANUAL.md)** | **[docs/en/USER_MANUAL.md](docs/en/USER_MANUAL.md)** | 13 模块完整使用手册：漫游防扣费、eUICC 切卡、多通道转发、AdGuard Home、代理清洗、自动签到、纯 SVG 行情、AI 简报、Codex Agent 与 RGB LED |
| **[AGENT_DEV_GUIDE.md](AGENT_DEV_GUIDE.md)** | **[docs/en/AGENT_DEV_GUIDE.md](docs/en/AGENT_DEV_GUIDE.md)** | AI Agent (Codex / Claude Code / Antigravity) 二次开发规范：无线 HTTP 运维 API、`/opt/ufi-automations` 插件钩子、排他锁与硬件红线 |
| **[HANDOVER.md](HANDOVER.md)** | **[docs/en/HANDOVER.md](docs/en/HANDOVER.md)** | 硬件参数档案、MSM8916 Linux 6.4 内核避坑记录与断点交接文档 |
| **[CHANGELOG.md](CHANGELOG.md)** | **[docs/en/CHANGELOG.md](docs/en/CHANGELOG.md)** | 版本迭代与发行记录 |

---

## 系统架构一览

```text
====================================================================
高通骁龙 410 (MSM8916 · 4x A53 · 512MB RAM · 4GB eMMC)
Debian 12 Bookworm (aarch64 · Linux 6.4 · noatime + 纯内存 journald)
====================================================================
UFI-Manager 控制中枢 (Python 3.11 + aiohttp · Port 80 · ~50MB RSS)
  ├─ Web 界面  : Shadcn / Geist 单套响应式 SPA (中文/EN 一键切换)
  ├─ 蜂窝通信  : ModemManager + QMI + lpac eUICC + SIM 射频控制
  ├─ 智能转发  : SMTP (HTML/CID) / Webhook / Bark / TG / 飞书 / 钉钉
  ├─ 无线网络  : 智能上级 STA + 16s AP 回退 + Reset 键 2 秒强开热点
  ├─ 网络增强  : AdGuard Home (:53 双栈) + 按需 Mihomo (待机 0 MB)
  ├─ 自动化    : B站多账号 + 贴吧全吧 + 纯SVG行情/SGOV + AI前沿简报
  ├─ AI 终端   : 轻量级 Codex Web/CLI Agent + Git 自动快照回滚
  └─ 硬件守护  : TSENS 5路真测温 + MPSS 掉线自愈 + 7色数字 RGB LED
--------------------------------------------------------------------
访问入口 : USB RNDIS (192.168.69.1) | 局域网 (http://ufi.local)
应急救砖 : 独立热点 (.68.1) | 原生 WinUSB ADB | 高通 9008 Firehose
====================================================================
```

---

## 界面实机画廊（横屏 & 竖屏全 13 模块）

> 全部 **58 张双语截图**（29 张中文 + 29 张英文）均在**电脑本地**由 [`scripts/gen_docs_screenshots.py`](scripts/gen_docs_screenshots.py) 驱动无头浏览器对真实前端与 100% 虚构脱敏数据渲染而成——**对 410 设备零负载、零隐私泄露**，并在每次通过 `scripts/release.py` 发版时自动同步刷新。Web 控制台内置纯前端轻量级 **`中文 / EN`** 实时切换开关（`static/i18n.js`，零后端开销，默认中文）。

### 精选核心界面一览（桌面横屏 `1440×900`）

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/desktop/01_dash.png" alt="仪表盘深色" />
      <br /><sub><b>01 · 仪表盘（深色）</b>— 信号/TSENS 硬件温控/24h 脚本预告/实时进程管理</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/desktop/00_hero_light.png" alt="仪表盘明亮" />
      <br /><sub><b>00 · 仪表盘（明亮）</b>— 零轮询 NOAA 日出日落自动切换明亮/黑暗主题</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/desktop/11_intel_market.png" alt="纯矢量SVG行情与SGOV除息" />
      <br /><sub><b>11 · 行情纯矢量 SVG & SGOV 除息</b>— 国内直连零限流，零光栅图内存零消耗</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/desktop/12_term_agent.png" alt="Codex AI Agent 终端" />
      <br /><sub><b>12 · 轻量级 AI Agent (`Codex` 模式)</b>— 多模型/推理深度热换 + Git 自动快照回滚</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/desktop/09_sub.png" alt="多机场代理订阅清洗中心" />
      <br /><sub><b>09 · 代理订阅清洗中心</b>— 按需拉起 Mihomo，测速/AI解锁/IP纯净度/Secret Gist 同步</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/desktop/10_checkin.png" alt="B站多账号与贴吧全吧签到" />
      <br /><sub><b>10 · 每日自动签到</b>— B站多账号每日 65 经验 (2026 WBI) + TiebaLite 两段式全吧签到</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>展开查看全部 13 个管理模块完整横屏截图（桌面端 <code>1440×900</code> · 共 16 张）</b></summary>
<br />
<table>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/01_dash.png" alt="仪表盘" /><br /><sub><b>01 · 仪表盘（深色）</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/02_cell.png" alt="移动网络与流量监控" /><br /><sub><b>02 · 移动网络 & 流量监控（漫游防扣费硬锁 / LTE 锁频 / USSD）</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/03_sms.png" alt="短信收发中心" /><br /><sub><b>03 · 短信中心（中文长短信双向网页收发）</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/04_calls.png" alt="来电拦截与记录" /><br /><sub><b>04 · 来电拦截 & 记录</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/05_euicc.png" alt="eUICC / eSIM 白卡管理" /><br /><sub><b>05 · eUICC / eSIM 白卡管理（lpac v2.3.0 网页切卡）</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/06_fwd.png" alt="智能转发引擎" /><br /><sub><b>06 · 智能转发引擎（多邮箱 SMTP / Webhook / Bark / TG / 飞书）</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/07_wifi.png" alt="WiFi热点与上级联网" /><br /><sub><b>07 · WiFi & 热点（智能 STA 上级联网 + 16s AP 回退）</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/08_dns.png" alt="DNS去广告与防污染" /><br /><sub><b>08 · DNS 去广告（AdGuard Home 10万规则 + 本地域名）</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/09_sub.png" alt="代理订阅清洗" /><br /><sub><b>09 · 代理订阅清洗（按需 Mihomo + Gist 同步）</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/10_checkin.png" alt="每日自动签到" /><br /><sub><b>10 · 每日自动签到（B站多账号 + 贴吧全吧）</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/11_intel_market.png" alt="行情与除息监控" /><br /><sub><b>11a · 行情与 AI 研报 — 纯矢量 SVG 走势与 SGOV 除息</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/11b_intel_news.png" alt="AI科技前沿简报" /><br /><sub><b>11b · 行情与 AI 研报 — 低成本 AI 科技前沿简报</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/12_term_agent.png" alt="AI Agent Codex终端" /><br /><sub><b>12a · AI Agent & 终端 — Codex 对话与自动 Git 快照</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/12b_term_shell.png" alt="Root 命令行终端" /><br /><sub><b>12b · AI Agent & 终端 — 网页 Root Shell（零 SSH 直连运维）</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/13_sys.png" alt="极客工具箱与7色RGB LED" /><br /><sub><b>13 · 极客工具箱（TSENS 温控 / 7色 RGB LED 试灯 / 闪存保护 / 救砖）</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/desktop/00_hero_light.png" alt="明亮主题" /><br /><sub><b>00 · 明亮主题（自动抑制移动端强制深色反灰）</b></sub></td>
  </tr>
</table>
</details>

<details>
<summary><b>展开查看全部 13 个管理模块完整竖屏截图（手机端 <code>390×844</code> · 共 13 张）</b></summary>
<br />
<table>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/01_dash.png" width="240" alt="手机仪表盘" /><br /><sub><b>01 · 仪表盘</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/02_cell.png" width="240" alt="手机移动网络" /><br /><sub><b>02 · 移动网络 & 流量</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/03_sms.png" width="240" alt="手机短信中心" /><br /><sub><b>03 · 短信中心</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/04_calls.png" width="240" alt="手机来电拦截" /><br /><sub><b>04 · 来电拦截</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/05_euicc.png" width="240" alt="手机eUICC" /><br /><sub><b>05 · eUICC / eSIM</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/06_fwd.png" width="240" alt="手机智能转发" /><br /><sub><b>06 · 智能转发</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/07_wifi.png" width="240" alt="手机WiFi热点" /><br /><sub><b>07 · WiFi & 热点</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/08_dns.png" width="240" alt="手机DNS去广告" /><br /><sub><b>08 · DNS 去广告</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/09_sub.png" width="240" alt="手机代理清洗" /><br /><sub><b>09 · 代理订阅清洗</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/10_checkin.png" width="240" alt="手机每日签到" /><br /><sub><b>10 · 每日自动签到</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/11_intel_market.png" width="240" alt="手机行情SVG" /><br /><sub><b>11 · 行情 & AI 研报</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/12_term_agent.png" width="240" alt="手机AI Agent" /><br /><sub><b>12 · AI Agent & 终端</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/mobile/13_sys.png" width="240" alt="手机极客工具箱" /><br /><sub><b>13 · 极客工具箱</b></sub></td>
    <td width="33%" align="center"><sub><i>单套响应式 DOM<br />零横向滚动溢出</i></sub></td>
    <td width="33%" align="center"><sub><i>100% 单色 Lucide SVG<br />自动跟随日出日落主题</i></sub></td>
  </tr>
</table>
</details>

---

## 核心功能全景（13 大模块）

| 分组 | 模块 | 核心能力 |
|---|---|---|
| **概览** | **01 · 仪表盘** | 实时信号 `RSRP/SINR/频段`、5 路片上 TSENS 硬件测温、内存/ZRAM/闪存水位、**未来 12h/24h/48h 定时脚本预告**、**核心服务启停与 Top 进程管理器** |
| **蜂窝与通信** | **02 · 移动网络 & 流量** | **SIM 射频开关**（运行时低功耗，冷启动保持关闭）、外置卡槽诊断和限次恢复、**漫游防扣费硬锁**、永久禁流 ICCID 黑名单、LTE FDD `B1/B3/B5` 锁频、手动选网、APN 切换、USSD (`*100#`) 与流量限额断流 |
| **蜂窝与通信** | **03 · 短信收发中心** | 双向中文长短信收发（网页端直接编辑发短信）、SQLite 持久化去重、收件自动清理 SIM 卡缓存防满卡拒收 |
| **蜂窝与通信** | **04 · 来电拦截 & 记录** | 自动拒接来电并记录来电号码推送转发（兼容支持 2G/3G CSFB 网络，附无 VoLTE 固件限制说明与补救方案） |
| **蜂窝与通信** | **05 · eUICC / eSIM 白卡** | 内置隔离编译 `lpac v2.3.0` + `libqmi 1.36`，无需手机即可在网页读取标准 SGP.22 白卡 EID、Profile 列表并一键切换激活 eSIM |
| **转发与无线** | **06 · 智能转发引擎** | 多邮箱 **SMTP**（SSL 465 / STARTTLS 587，兼容 QQ / 163 / Gmail，支持 HTML 富文本）、自定义 Webhook、PushPlus、Bark、Telegram、飞书、钉钉、ServerChan；关键词正则过滤 + 离线指数退避重试 |
| **转发与无线** | **07 · WiFi & 热点** | 单射频智能调度：接电源常驻时自动连入上级 WiFi 零蜂窝流量运行（`http://ufi.local`）；启动时若约 16 秒轮询未能连接则尝试热点 `UFI-410-Manager`。管理程序运行时按 Reset 2–3 秒可切回热点 |
| **网络增强** | **08 · DNS 去广告** | 原生 ARM64 **AdGuard Home** 接管 53 端口 IPv4/IPv6 双栈（与 `dnsmasq` DHCP 零冲突），支持本机 DNS 同步与客户端接入提示栏、10 万+ `anti-AD` 规则 + 阿里/腾讯 DoH/DoT 防污染、纯内存日志与本地域名重写 |
| **网络增强** | **09 · 代理订阅清洗** | ARM64 **Mihomo** 按需运行，聚合多订阅，检测延迟与服务可用性，缓存 IP 评级 36 小时。所有代理流量跟随 `🚀 节点选择`，支持地区内稳连或手动指定节点。同步至 GitHub Secret Gist 和 `/sub/clean.yaml` |
| **网络增强** | **10 · 每日自动签到** | **Bilibili 多账号每日 65 经验**（主账号 + 任意数量附加小号，2026 WBI + `buvid3` 自动登录/观看/分享/投币/漫画）+ **百度贴吧 TiebaLite 两段式全吧签到**（官方 `msign` 一键签 + 慢速逐吧补签），共享排他锁与蜂窝模式静音守卫 |
| **网络增强** | **11 · 行情与 AI 研报** | ① **纯矢量 SVG 行情 & SGOV 除息**：国内直连零限流（新浪美股 + Binance Vision），默认追踪 `QQQM/SPYM/BTC/ETH/SGOV`，网页纯 SVG 交互曲线（`7D/30D/90D`）+ 纯 HTML/CSS 邮件走势图，零光栅图内存/闪存开销；② **低成本 AI 科技前沿简报**：OpenAI / DeepMind / HF / MIT / HN / Ars 权威源，默认 DeepSeek 单次 ~1.5k tokens 生成 `24h/72h` 中文前瞻简报直推邮箱 |
| **运维与开发** | **12 · AI Agent & 终端** | 纯 Python 零 Node.js（待机 0 MB），网页三段切换（`AI Agent (Codex)` / `Raw Root Shell` / `AI 模型与 API 密钥`）+ SSH `ufi-agent` 命令；支持多服务商热换、**仅大陆直连保护 (`direct_only`)**、模型与推理深度切换（`off/low/medium/high`）、5 安全本机工具、`/compact` 压缩与 `/opt/ufi-automations` Git 快照回滚 |
| **运维与开发** | **13 · 极客工具箱** | TSENS 5 路硬件真测温闭环动态温控、基带限次恢复（不触发整机重启）、闪存免磨损策略、AT 指令台、一键 Fastboot 救砖、以及直驱 `UFI103S_V02` 真实 GPIO 22/21/20 的 **7 色 9 级多节奏 RGB LED 状态机**（含夜间防光污染与新短信青灯三连闪） |

---

## 硬件兼容与已知局限（刷机前必读）

### 已验证兼容硬件

| 主板型号 | 芯片 / 内存 / 存储 | 适配状态 | 关键硬件备注 |
|---|---|---|---|
| **`UFI103S_V02`**（主力验证板） | MSM8916 / 512MB / 4GB | **已实机测试** | SIM MUX `GPIO 0-3` (`gpio514=1` 外置卡槽)，RGB LED `GPIO 22/21/20` (`gpio534/533/532`) |
| **`UFI001C` (`thwc,ufi001c`)** | MSM8916 / 512MB / 4GB | **高度兼容** | 电路引脚与 `UFI103S_V02` 高度一致，`system_ctl.py` 自动兼容 sysfs LED 回落 |
| **`UZ801` / 同类 OpenStick 410** | MSM8916 / 512MB / 4GB | **软件通用** | 仅需按主板修改 `ufi-sim-mux.sh` 切卡 GPIO 与 LED 引脚映射 |

### 硬件规格边界与已知局限

> **SIM 卡兼容性**。部分 410 棒子与某些 SIM 卡之间可能存在电气兼容性问题。软件无法保证所有组合都能稳定识卡。尝试恢复前请先查看[识卡诊断说明](USER_MANUAL.md#sim-detection)。

1. **无 VoLTE / IMS 语音固件**：出厂射频固件 `UFI103_CT` 仅含传统 2G/3G CSFB 电路域语音。若所在运营商网络已退网 2G/3G 或关闭纯 4G 卡 CSFB，基带侧无法收到来电信令（支持 2G/3G CSFB 的网络仍可触发自动拒接与记录）。
2. **4G 频段与单天线吞吐上限**：`UFI103S_V02` 射频前端仅含 FDD **`B1 / B3 / B5`** 且为 `1×1 SISO` 单天线（无 TDD `B38–B41`、无载波聚合）。空载下行约 `16~22 Mbps`、上行可达 `30 Mbps`；高负荷时段可通过网页端 LTE 锁频按需切换 `B1/B3/B5`。
3. **单射频 2.4GHz WiFi (`WCN3620`)**：主线 `wcn36xx` 驱动不支持单芯片 AP+STA 并发，采用**智能 STA + 16s 自动 AP 回退 + Reset 键 2 秒急救**方案。
4. **无电池（断电丢 RTC）**：内置 **NTP + HTTP Date + 4G 基站 NITZ** 三通道自动校时，并自动回溯校准开机早期 `1970` 时间戳。
5. **数字开关型三色 LED**：物理三色灯珠接在数字 GPIO 上，支持 7 色混光与多种节奏（快/慢闪、双搏心跳、红蓝交替），不支持硬件 PWM 无级亮度渐变。
6. **三大绝对硬件红线（严禁触碰）**：
   - 严禁读写 `/sys/class/leds/mmc0::/*`（触发 MSM8916 Linux 6.4 瞬间内核 Panic 重启）。
   - 严禁读取 QFPROM 安全区 `0x0005c000+0x00..0xBF`（触发 TrustZone XPU 复位；测温严格只读 `0xD0..0xD7` 与 `0xEF`）。
   - 严禁全量读取 `/sys/kernel/debug/regmap/0-00/registers`（误触 PM8916 PON/WDOG 触发复位）。

---

## 快速开始

### 1. 全新 410 设备从零刷机
请按 **[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)** 操作（务必先备份原机 `modemst1` / `modemst2` / `fsg` EFS 基带分区）。

### 2. 已刷入 Debian 12 的设备一键部署 / 升级 `UFI-Manager`
通过 USB 接入电脑（确认 `192.168.69.1` SSH 连通后）：

```bash
git clone https://github.com/oukai0529/ufi410-linux-console.git
cd ufi410-linux-console

# 确认 scripts/deploy_ufi_manager.py 中的 SSH 私钥路径与主机 IP 后执行：
python scripts/deploy_ufi_manager.py
```

部署完成后，浏览器访问 `http://192.168.69.1`（USB）或 `http://ufi.local`（局域网），默认账号 **`admin`** / 密码 **`admin123`**（首次登录后请在「极客工具箱」修改密码）。

---

**连接与升级提示**。局域网域名解析超时，请使用路由器分配的 IPv4 地址。普通管理台升级无需重刷。已有设备的 USB 地址若不稳定，请看[USB 单独更新步骤](FLASH_AND_RECOVERY.md)。旧版源码历史和标签已清理，已有旧克隆的开发者请先保存自己的改动，从新克隆继续工作。

## 本地自动截图与一键发版流

本仓库在宿主机端配置了完整的**零设备负载自动化交付流水线**（适合个人日常维护与 AI Agent 协作发版）：

```text
1. 本地改代码并部署真机实测      -> python scripts/deploy_ufi_manager.py
2. 电脑本地自动重截 58 张双语图  -> python scripts/gen_docs_screenshots.py
3. 双轮零泄密与 2 MB 文件体检    -> 阻断密钥 / Cookie / 隐私 / 大文件
4. 递增 VERSION + 更新 CHANGELOG -> 在干净分支 main 提交并打 vX.Y.Z 标签
5. 读取本地 PAT 推送至 GitHub    -> Actions 云端校验打包并发布 Release
```

### 日常命令速查

```bash
# 仅在电脑本地重新生成 58 张中英双语横屏/竖屏脱敏截图（约 25 秒，不连设备、零负载）
python scripts/gen_docs_screenshots.py

# 仅执行全仓库防泄密与大文件体检（不提交不推送）
python -m unittest discover -s tests -v
python scripts/release.py --check --history

# 一键发布新次版本（自动重截 29 张图 -> 安全体检 -> 升版 -> 提交打 tag -> 推 GitHub 发 Release）
python scripts/release.py --bump minor --notes "EN summary / 中文摘要" --push

# 纯后端热修（跳过重截界面图，加快发版）
python scripts/release.py --bump patch --notes "EN fix / 中文修复" --skip-screenshots --push
```

> **发布前检查**。脚本扫描受 Git 跟踪的当前文本文件，包括检查脚本本身，并限制文件大小为 2 MB。个人匹配规则仅放在 Git 忽略的 `build/keys/release_private_patterns.json` 中，格式为 `[["说明", "正则表达式", false]]`，最后一项控制是否忽略大小写。请手动复核变更、图片和历史记录。删除当前版本中的敏感内容后，旧提交和标签仍可保留原文。

---

## 仓库目录结构

```text
├── README.md / README_zh.md            # 中英双语项目主页
├── docs/en/                            # 完整英文技术文档集
├── docs/screenshots/{desktop,mobile}/    # 自动生成的 29 张中文零隐私示例截图
├── docs/screenshots/en/{desktop,mobile}/ # 自动生成的 29 张英文零隐私示例截图
├── USER_MANUAL.md / FLASH_AND_RECOVERY.md / AGENT_DEV_GUIDE.md / HANDOVER.md
├── VERSION / CHANGELOG.md / LICENSE    # 版本号、变更日志与 MIT 开源协议
├── .github/workflows/release.yml       # GitHub Actions 自动校验、打包与发布流
├── scripts/                            # 宿主机部署、刷机、本地截图与一键发版工具
└── ufi-manager/                        # 设备端核心控制中心（Python 3.11 + aiohttp）
```

---

## 开源致谢

本项目基于以下优秀开源项目构建，特此致谢：OpenStick / `msm8916-mainline`、`bkerler/edl`、`estkme-group/lpac`、AdGuard Home、Mihomo (`MetaCubeX`)、`zzc10086/TiebaLite`、FlClash 与 Shadcn UI / Vercel Geist 设计语言。
