<div align="center">

# UFI-410 Linux Console (`UFI-Manager`)

**把几十块钱的高通骁龙 410 (`MSM8916`) 4G 随身 WiFi 棒子，变成 24/7 超低功耗全能个人通信中枢、家庭去广告 DNS、多机场订阅清洗器、自动化微服务与本地 Codex AI Agent 终端。**

[![GitHub Release](https://img.shields.io/github/v/release/oukai0529/ufi410-linux-console?style=flat-square&color=10b981&label=Release)](https://github.com/oukai0529/ufi410-linux-console/releases)
[![Release CI](https://img.shields.io/github/actions/workflow/status/oukai0529/ufi410-linux-console/release.yml?style=flat-square&label=Auto%20Release)](https://github.com/oukai0529/ufi410-linux-console/actions/workflows/release.yml)
[![Platform](https://img.shields.io/badge/Platform-MSM8916%20Debian%2012%20ARM64-18181b?style=flat-square)](#硬件支持与客观局限刷机前必读)
[![Web UI](https://img.shields.io/badge/UI-Shadcn%20%2F%20Vercel%20Geist%20(Zero%20CDN)-2563eb?style=flat-square)](#界面实机画廊横屏--竖屏全-13-模块)
[![Footprint](https://img.shields.io/badge/RAM%20RSS-~50%20MB%20Idle-f59e0b?style=flat-square)](#系统架构图)
[![License: MIT](https://img.shields.io/badge/License-MIT-6366f1?style=flat-square)](LICENSE)

<p>
  <a href="#界面实机画廊横屏--竖屏全-13-模块">界面画廊</a> ·
  <a href="#系统架构图">系统架构</a> ·
  <a href="#核心功能全景13-大模块">13 大模块</a> ·
  <a href="#硬件支持与客观局限刷机前必读">硬件边界</a> ·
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

<p><sub>单套 <b>Shadcn UI / Vercel Geist</b> 响应式界面（零外部框架与 CDN），随本地日出日落自动切换明亮/黑暗主题；上方截图由本仓库自动脱敏演示生成器渲染，不含任何个人隐私信息。</sub></p>

</div>

---

## 文档导航（按需直达）

| 文档 | 面向读者与核心内容 |
|---|---|
| **[README.md](README.md)**（本页） | 项目总览、Mermaid 架构图、13 模块全界面横竖屏画廊、硬件边界、快速上手与自动发版流 |
| **[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)** | **从零刷机与救砖全指南**：原机 EFS 备份、Win11 内存完整性 (HVCI) 驱动绕过、9008 / Fastboot 直刷 Debian 12 与变砖急救 |
| **[USER_MANUAL.md](USER_MANUAL.md)** | **13 模块保姆级使用手册**：防漫游锁卡、eUICC 切卡、多邮箱转发、AdGuard Home、代理清洗、多账号签到、纯 SVG 行情、AI 简报、Codex Agent 与 7 色 RGB LED |
| **[AGENT_DEV_GUIDE.md](AGENT_DEV_GUIDE.md)** | **AI Agent (Codex / Claude Code / Antigravity) 二次开发规范**：无线 HTTP 运维 API、`/opt/ufi-automations` 插件钩子、排他锁与硬件红线 |
| **[HANDOVER.md](HANDOVER.md)** | **深度硬件交接与内核避坑档案**：完整记录已攻克的 MSM8916 Linux 6.4 暗坑与硬件禁区（严禁回退） |
| **[CHANGELOG.md](CHANGELOG.md)** | 版本迭代与发行记录 |

---

## 系统架构图

```mermaid
flowchart TB
    subgraph Access["接入与底层救砖层"]
        direction TB
        USB["USB RNDIS 免驱 (192.168.69.1 · 不抢电脑网) + 原生 WinUSB ADB / 9008 救砖"]
        NET_IN["局域网 STA + mDNS (http://ufi.local) · 独立管理热点 AP (192.168.68.1 · Reset 2秒强开)"]
    end

    subgraph Console["UFI-Manager 控制中枢 (Python 3.11 + aiohttp · Port 80 · ~50 MB RSS · SQLite WAL)"]
        direction TB
        UI["Shadcn UI / Vercel Geist 单套响应式 SPA (13 模块 · 单色 Lucide SVG · 日出日落自动主题)"]

        subgraph Modules["五大能力域"]
            direction TB
            M1["蜂窝与通信 · ModemManager / QMI · lpac v2.3.0 eUICC · 漫游防扣费硬锁 · LTE 锁频"]
            M2["转发与无线 · SMTP HTML+CID / Webhook / Bark / TG / 飞书 · 智能 STA + 16s AP 回退"]
            M3["网络增强 · AdGuard Home (Port 53) · 按需 Mihomo 订阅清洗 (0 MB 待机) · Secret Gist"]
            M4["自动化中枢 · B站多账号 65 经验 + 贴吧全吧 · 纯代码 SVG 行情 + SGOV · AI 前沿简报"]
            M5["AI 终端与守护 · 轻量级 Codex Agent (Git 快照) · TSENS 5路温控 · MPSS 自愈 · 7色 RGB LED"]
        end

        UI --> Modules
    end

    subgraph Hardware["高通骁龙 410 硬件底座 (UFI103S_V02 · MSM8916 · Debian 12 Linux 6.4)"]
        direction TB
        SOC["4x Cortex-A53 · 512MB RAM + 256MB ZRAM · 4GB eMMC (noatime + 纯内存日志)"]
        RF["基带 UFI103_CT (FDD B1/B3/B5) · SIM MUX GPIO514 · WCN3620 WiFi · RGB GPIO534/533/532"]
    end

    Access --> Console
    Console --> Hardware
```

---

## 界面实机画廊（横屏 & 竖屏全 13 模块）

> 所有截图均在**电脑本地**由 [`scripts/gen_docs_screenshots.py`](scripts/gen_docs_screenshots.py) 自动驱动无头浏览器对真实前端源码 + 100% 虚构脱敏数据渲染而成——**对 410 棒子本身零负载、零隐私泄露**，且会在每次通过 `scripts/release.py` 发布新版本时自动刷新。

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
    <td width="33%" align="center"><sub><i>单套响应式 DOM<br />无独立移动端割裂页面<br />零横向滚动溢出</i></sub></td>
    <td width="33%" align="center"><sub><i>100% 单色 Lucide SVG<br />自动跟随日出日落主题</i></sub></td>
  </tr>
</table>
</details>

---

## 核心功能全景（13 大模块）

| 分组 | 模块 | 核心亮点 |
|---|---|---|
| **概览** | **01 · 仪表盘** | 实时信号 `RSRP/SINR/频段`、5 路片上 TSENS 硬件测温、内存/ZRAM/闪存水位、**未来 12h/24h/48h 定时脚本预告**、**核心服务启停与 Top 进程管理器** |
| **蜂窝与通信** | **02 · 移动网络 & 流量** | **漫游防扣费硬锁**（海外保号卡如英国 giffgaff / 港卡零偷跑 + 永久禁流 ICCID 黑名单）、LTE FDD `B1/B3/B5` 锁频、手动选网、APN 一键切换、USSD (`*100#`) 查询、分卡流量限额断流 |
| **蜂窝与通信** | **03 · 短信收发中心** | 双向中文长短信收发（网页端直接编辑发短信）、SQLite 持久化去重、收件自动清理 SIM 卡缓存防满卡拒收 |
| **蜂窝与通信** | **04 · 来电拦截 & 记录** | 自动拒接来电并记录来电号码推送转发（完整兼容支持 2G/3G CSFB 漫游卡，提供无 VoLTE 固件说明与补救方案） |
| **蜂窝与通信** | **05 · eUICC / eSIM 白卡** | 内置隔离编译 `lpac v2.3.0` + `libqmi 1.36`，无需手机即可在网页读取标准 SGP.22 白卡 EID、Profile 列表并一键切换激活 eSIM |
| **转发与无线** | **06 · 智能转发引擎** | 多邮箱 **SMTP**（SSL 465 / STARTTLS 587，原生兼容 QQ / 163 / Gmail，支持 HTML 富文本）、自定义 Webhook、PushPlus、Bark、Telegram、飞书、钉钉、ServerChan；关键词正则过滤 + 离线指数退避重试 |
| **转发与无线** | **07 · WiFi & 热点** | 单射频智能调度：插插座自动连入上级 WiFi 零流量转发（`http://ufi.local`）；断网 16s 自动切回热点 `UFI-410-Manager`；任意时刻长按 Reset 键 2 秒强开热点救场 |
| **网络增强** | **08 · DNS 去广告** | 原生 ARM64 **AdGuard Home** 接管 53 端口（与 `dnsmasq` DHCP 零冲突），默认 10 万+ `anti-AD` 规则 + 阿里/腾讯 DoH/DoT 防污染、纯内存日志零闪存磨损、本地域名重写与代理兜底更新 |
| **网络增强** | **09 · 代理订阅清洗** | 原生 ARM64 **Mihomo** 严格按需拉起、用完即杀（**待机 0 MB 内存**）；多订阅聚合提取余量、延迟初筛、Gemini/ChatGPT/Claude/Netflix/GitHub 解锁检测、36h 缓存住宅 IP 纯净度分级、粘性 `fallback` 防风控分组，自动借活节点推送私有 GitHub Secret Gist + `/sub/clean.yaml` |
| **网络增强** | **10 · 每日自动签到** | **Bilibili 多账号每日 65 经验**（主账号 + 任意数量附加小号，2026 WBI + `buvid3` 自动登录/观看/分享/投币/漫画）+ **百度贴吧 TiebaLite 两段式全吧签到**（官方 `msign` 一键签 + 慢速逐吧补签），共享排他锁与 4G 自动静音守卫 |
| **网络增强** | **11 · 行情与 AI 研报** | ① **纯矢量 SVG 行情 & SGOV 除息**：国内直连零限流（新浪美股 + Binance Vision），默认追踪 `QQQM/SPYM/BTC/ETH/SGOV`，网页纯 SVG 交互曲线（`7D/30D/90D`）+ 纯 HTML/CSS 邮件走势图，零光栅图内存/闪存开销；② **低成本 AI 科技前沿简报**：OpenAI / DeepMind / HF / MIT / HN / Ars 权威源，默认 DeepSeek 单次 ~1.5k tokens 生成 `24h/72h` 中文前瞻简报直推邮箱 |
| **运维与开发** | **12 · AI Agent & 终端** | 纯 Python 零 Node.js（待机 0 MB），网页三段切换（`AI Agent (Codex)` / `Raw Root Shell` / `AI 模型与 API 密钥`）+ SSH `ufi-agent` 命令；支持多服务商热换、**仅大陆直连保护 (`direct_only`)**、模型与推理深度切换（`off/low/medium/high`）、5 安全本机工具、`/compact` 压缩与 `/opt/ufi-automations` Git 快照回滚 |
| **运维与开发** | **13 · 极客工具箱** | TSENS 5 路硬件真测温闭环动态温控、24/7 MPSS 基带热自愈看门狗、闪存免磨损策略、AT 指令台、一键 Fastboot 救砖、以及直驱 `UFI103S_V02` 真实 GPIO 22/21/20 的 **7 色 9 级多节奏 RGB LED 状态机**（含夜间防光污染与新短信青灯三连闪） |

---

## 硬件支持与客观局限（刷机前必读）

### 已验证兼容硬件

| 主板型号 | 芯片 / 内存 / 存储 | 适配状态 | 关键硬件备注 |
|---|---|---|---|
| **`UFI103S_V02`**（主力实测机） | MSM8916 / 512MB / 4GB | **100% 全功能实测** | SIM MUX `GPIO 0-3` (`gpio514=1` 外置卡槽)，RGB LED `GPIO 22/21/20` (`gpio534/533/532`) |
| **`UFI001C` (`thwc,ufi001c`)** | MSM8916 / 512MB / 4GB | **高度兼容** | 电路引脚与 `UFI103S_V02` 高度一致，`system_ctl.py` 自动兼容 sysfs LED 回落 |
| **`UZ801` / 同类 OpenStick 410** | MSM8916 / 512MB / 4GB | **软件完全通用** | 仅需按主板修改 `ufi-sim-mux.sh` 切卡 GPIO 与 LED 引脚映射 |

### 诚实的硬件客观局限（非软件 Bug）

1. **无 VoLTE / IMS 语音固件**：电信定制射频固件 `UFI103_CT` 仅含传统 2G/3G CSFB 电路域语音。若国内运营商已退网 2G/3G 或关闭纯 4G 卡 CSFB，芯片无法收到来电信令（支持 2G/3G 漫游网络的卡仍可触发自动拒接与记录）。
2. **4G 频段与单天线物理上限**：`UFI103S_V02` 射频前端仅含 FDD **`B1 / B3 / B5`** 且为 `1×1 SISO` 单天线（无移动大容量 TDD `B38–B41`、无载波聚合）。空载下行约 `16~22 Mbps`、上行可达 `30 Mbps`；晚高峰单载波 FDD B3 可能出现下行拥塞、上行飞快的非对称速率，可用网页端锁频切至 `B1/B5`。
3. **单射频 2.4GHz WiFi (`WCN3620`)**：主线 `wcn36xx` 驱动不支持单芯片 AP+STA 并发，因此采用**智能 STA + 16s 自动 AP 回退 + Reset 键 2 秒急救**方案。
4. **无电池（断电丢 RTC）**：内置 **NTP + HTTP Date + 4G 基站 NITZ 原子钟** 三通道自动校时，并自动回溯校准开机早期 `1970` 时间戳。
5. **数字开关型三色 LED**：物理三色灯珠接在纯数字 GPIO 上，支持 7 色混光与多种数字节奏（快/慢闪、双搏心跳、红蓝交替），不支持硬件 PWM 无级亮度呼吸渐变。
6. **三大绝对硬件红线（严禁触碰）**：
   - 严禁读写 `/sys/class/leds/mmc0::/*`（触发 MSM8916 Linux 6.4 瞬间内核 Panic 重启）。
   - 严禁读取 QFPROM 安全区 `0x0005c000+0x00..0xBF`（触发 TrustZone XPU 复位；测温严格只读 `0xD0..0xD7` 与 `0xEF`）。
   - 严禁全量读取 `/sys/kernel/debug/regmap/0-00/registers`（误触 PM8916 PON/WDOG 触发复位）。

---

## 快速开始

### 1. 全新 410 棒子从零刷机
请严格按 **[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)** 操作（务必先备份原机 `modemst1` / `modemst2` / `fsg` EFS 基带分区！）。

### 2. 已刷入 Debian 12 的棒子一键部署 / 升级 `UFI-Manager`
将棒子通过 USB 插入电脑（确认 `192.168.69.1` SSH 连通后）：

```bash
# 1. 克隆仓库
git clone https://github.com/oukai0529/ufi410-linux-console.git
cd ufi410-linux-console

# 2. 按需在 scripts/deploy_ufi_manager.py 中确认你的 SSH 私钥路径与主机 IP
# 3. 一键打包流式部署并自动重启服务（自动处理 CRLF -> LF 与三层防缓存）
python scripts/deploy_ufi_manager.py
```

部署完成后，浏览器访问 `http://192.168.69.1`（USB）或 `http://ufi.local`（局域网），默认账号 **`admin`** / 密码 **`admin123`**（首次登录后请在「极客工具箱」修改密码）。

---

## 本地自动截图与一键发版流

本仓库在电脑本地配置了完整的**零棒子负载自动化交付流水线**（适合个人日常维护，也适合让 Codex / Claude Code / Antigravity 改完代码后一键发布 `v1.1.0`、`v1.2.0`）：

```mermaid
flowchart TB
    Edit["1. 本地改代码并部署棒子实测 (scripts/deploy_ufi_manager.py)"]
    Snap["2. 电脑本地自动重截 29 张脱敏横竖屏图 (scripts/gen_docs_screenshots.py · 零棒子负载)"]
    Audit["3. 全仓库双轮零泄密与 2 MB 文件防线体检 (阻断 API Key / Cookie / 隐私 / 大文件)"]
    Commit["4. 自动递增 VERSION + 追加 CHANGELOG.md + Git Commit & 打 Annotated Tag"]
    Push["5. 读取本地 GitHub PAT 推送干净分支 main 与 Tag (永不推送含历史隐私的旧分支)"]
    CI["6. GitHub Actions 云端二次校验 + 自动打包 tar.gz & SHA256SUMS 发布正式 Release"]

    Edit --> Snap --> Audit --> Commit --> Push --> CI
```

### 日常使用命令速查

```bash
# 1) 仅在电脑本地重新生成 29 张横屏/竖屏脱敏界面截图（约 15 秒，不连棒子、零负载）
python scripts/gen_docs_screenshots.py

# 2) 仅执行全仓库防泄密与大文件安全体检（不提交不推送）
python scripts/release.py --check

# 3) 一键发布新小版本（自动重截 29 张图 -> 零泄密体检 -> 升 VERSION & CHANGELOG -> 提交打 tag -> 推 GitHub 触发 Release）
python scripts/release.py --bump minor --notes "版本更新摘要" --push

# 4) 纯后端微调热修（无需重截界面图，加快发版）
python scripts/release.py --bump patch --notes "修复某后端问题" --skip-screenshots --push

# 5) 指定精确版本号（仅本地提交打包演练，确认无误后再加 --push）
python scripts/release.py v1.2.0 --notes "重磅功能更新"
```

> **安全铁律**：`scripts/release.py` 在提交与推送前后会执行双轮正则体检，一旦发现任何 API Key、Cookie、邮箱授权码、手机号、真实 IMEI/EID、机场订阅链接、私钥或超过 2 MB 的文件即**强制熔断中止**；GitHub Token 仅存于已被 `.gitignore` 忽略的 `build/keys/github_repo_token.txt` 中，绝不入库。

---

## 仓库目录结构

```text
├── README.md                           # 本页（架构图、29 张全界面画廊与发版流）
├── USER_MANUAL.md                      # 13 模块保姆级使用手册与 LED 灯语
├── FLASH_AND_RECOVERY.md               # 9008 / Fastboot 刷机、Win11 驱动与救砖指南
├── AGENT_DEV_GUIDE.md                  # AI Agent 二次开发与 /opt/ufi-automations 规范
├── HANDOVER.md                         # 硬件档案、内核避坑与断点交接文档
├── VERSION / CHANGELOG.md / LICENSE    # 版本号、变更日志与 MIT 协议
├── .github/workflows/release.yml       # GitHub Actions 自动校验、打包与发布 Release
├── docs/screenshots/{desktop,mobile}/  # 自动生成的 29 张零隐私横竖屏示例截图
├── scripts/
│   ├── deploy_ufi_manager.py           # 单流 tar-over-SSH 一键热部署脚本
│   ├── gen_docs_screenshots.py         # 电脑本地零棒子负载 29 张脱敏 UI 截图生成器
│   ├── release.py                      # 一键自动截图 + 防泄密体检 + 升版 + GitHub 发版流
│   ├── fix_win11_usb_drivers.ps1       # Win11 HVCI 兼容 USB 驱动修复
│   ├── ufi_adb.py                      # 绕过宿主机 TUN/防火墙的纯 Python WinUSB ADB
│   ├── flash_debian_9008.py            # 9008 EDL Firehose 命令行直刷工具
│   ├── flash_debian_fastboot.py        # Fastboot 刷机脚本
│   ├── prepare_debian_flash.py         # OpenStick 镜像解包与原机 EFS/aboot 融合脚本
│   ├── provision_step1_base.py         # 首启基础配置（RNDIS/SSH/lpac/Avahi）
│   └── usb_ssh.ps1                     # USB 免密快捷 SSH 脚本
└── ufi-manager/                        # 棒子端核心控制中心（Python 3.11 + aiohttp + SQLite）
    ├── app.py / db.py / system_ctl.py / modem_ctl.py / wifi_ctl.py / forwarder.py
    ├── dns_ctl.py / sub_cleaner.py / checkin_ctl.py / agent_ctl.py / market_ctl.py / news_ctl.py
    ├── scripts/                        # 机内启动脚本、SIM 切卡、基带热恢复、ufi-cli、ufi-agent
    ├── systemd/                        # 全部 systemd 守护单元与 ufi-auto@.service 沙箱模板
    ├── automations/                    # /opt/ufi-automations 示例钩子与说明
    └── static/                         # Shadcn UI / Vercel Geist 单套统一响应式前端 SPA
```

---

## 开源致谢

本项目站在诸多优秀开源社区项目的肩膀之上，特此致谢：OpenStick / `msm8916-mainline`、`bkerler/edl`、`estkme-group/lpac`、AdGuard Home、Mihomo (`MetaCubeX`)、`zzc10086/TiebaLite`、FlClash 与 Shadcn UI / Vercel Geist 设计语言。
