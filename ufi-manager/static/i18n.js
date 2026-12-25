/* Lightweight pure-frontend i18n module for UFI-410 Console (中文 / EN).
 * - Default language: "zh" (zero runtime observer overhead).
 * - Language resolution: ?lang=en|zh (non-persistent override) -> localStorage("ufi_ui_lang") -> "zh".
 * - Lossless switching via WeakMap / original attribute storage.
 * - Exposes window.getUiLang(), window.setUiLang(lang), window.toggleUiLang().
 */
(function () {
  "use strict";

  var STORE_KEY = "ufi_ui_lang";
  var CJK_RE = /[\u4e00-\u9fff]/;
  var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, SVG: 1, TEXTAREA: 1 };
  var ATTRS = ["placeholder", "title", "aria-label"];

  // Exact Chinese -> English dictionary (covers all static HTML + dynamic JS UI labels)
  var ZH_TO_EN = {
    // SIM slot feedback
    "重新检测 SIM": "Redetect SIM",
    "将重启蜂窝基带，暂时中断蜂窝服务。确认继续？": "Restart the modem? Cellular service will be interrupted briefly.",
    "正在重启蜂窝基带…": "Restarting the modem…",
    "正在重新检测 SIM…": "Redetecting the SIM…",
    "基带自愈（仅在 QMI 端口丢失时自动重启基带）": "Modem recovery (automatic restart only if the QMI port disappears)",
    "卡片已识别，蜂窝射频尚未启用": "SIM detected, cellular radio still disabled",
    "基带或卡片正在操作，请稍后再试": "Modem or SIM busy. Try again shortly.",
    "BUSY: 基带或卡片操作正在进行中": "Modem or SIM busy",
    "BUSY: 基带恢复正在进行中": "Modem recovery in progress",
    "BUSY: 基带操作正在进行中": "Modem busy",
    "请先退出飞行模式": "Turn off airplane mode first",
    "飞行模式已开启": "Airplane mode enabled",
    "已退出飞行模式，SIM 开关仍关闭": "Airplane mode off. SIM still switched off.",
    "无法确认射频已关闭": "Could not verify radio shutdown",
    "请明确指定 SIM 开关状态": "Specify a SIM switch state",
    "请明确指定基带复位方式": "Specify a modem reset type",
    "请明确指定飞行模式状态": "Specify the airplane mode state",
    "请明确指定移动数据开关状态": "Specify the mobile data switch state",
    "尚未确认 SIM 驻网状态，已拒绝拨号": "Mobile data blocked until SIM registration is confirmed",
    "已取消拨号": "Mobile data connection cancelled",
    "基带恢复未完成，请查看启动日志": "Modem recovery incomplete. Check the startup log.",
    "基带管理服务重启失败或 QMI 端口未就绪": "ModemManager restart failed or QMI port unavailable",
    "未检测到 QMI 端口，请检查基带状态": "QMI port missing. Check the modem.",
    "基带恢复已跳过，请检查 SIM 开关": "Recovery skipped. Check the SIM switch.",
    "外置卡槽未检测到卡": "External SIM absent",
    "外置卡未应答": "No response from external SIM",
    "请检查外置卡接触": "Check external SIM contacts",
    "外置卡已掉电": "External SIM powered down",
    "SIM 需要解锁": "SIM locked",
    "正在初始化 SIM": "Initializing SIM",
    "卡已就绪，等待基带识别": "SIM ready, waiting for modem",
    "未检测到基带": "No modem detected",
    "卡槽状态未知": "Slot status unknown",
    "请勿反复开关。断电后检查卡片方向、卡套和触点。": "Avoid repeated toggles. Check the SIM, adapter and contacts with the power disconnected.",
    "外置卡槽未检测到卡，请断电后检查卡片方向、卡套和触点，勿反复开关": "No SIM in the external slot. Avoid repeated toggles. Check the SIM, adapter and contacts with the power disconnected.",
    "SIM 需要 PIN 或 PUK，请先核对卡片状态，勿反复尝试": "SIM requires a PIN or PUK. Check the card before retrying.",
    "外置卡槽未收到卡片应答，请断电后检查接触": "SIM did not respond. Disconnect power before checking contacts.",
    "外置卡槽报告卡片可能松动，请断电后检查接触": "SIM may be loose. Disconnect power before checking contacts.",
    "外置卡槽仍处于掉电状态": "External slot is still powered down",
    "卡片已就绪，基带管理服务尚未识别": "SIM ready, waiting for ModemManager",
    "已检测到 SIM，卡应用仍在初始化": "Card detected, SIM application initializing",
    "暂时无法确认外置卡槽状态": "External slot state unavailable",
    "已保存关闭设置，未能确认射频处于低功耗状态": "Off setting saved. Could not confirm radio power state.",
    "无法确认射频已开启，请检查基带状态": "Could not confirm radio activation. Check modem status.",
    "外置 SIM 已识别，驻网状态请查看仪表盘": "SIM detected. Check the dashboard for registration.",
    "已重新开启 SIM 蜂窝射频，外置 SIM 已识别，驻网状态请查看仪表盘": "Radio enabled and SIM detected. Check the dashboard for registration.",
    "SIM 蜂窝射频已关闭并注销基站（重启保持关闭）": "Radio in low power. Stays off after reboot.",
    "关闭时注销网络并进入低功耗，重启保持关闭": "Turn off to detach and enter low power. Stays off after reboot.",
    "已设置关闭蜂窝射频": "Cellular radio set to off",
    "· 重启后仍保持关闭。": "· Stays off after reboot.",
    "SIM 蜂窝射频": "SIM cellular radio",
    "已设置关闭，收短信前请重新开启蜂窝射频": "Turn the radio back on to receive SMS.",
    "正在开启蜂窝射频并核对外置卡槽…": "Enabling the radio and checking the external slot…",
    "正在注销网络并检查射频状态…": "Detaching and checking radio state…",
    "SIM 开关已关闭": "SIM switch off",
    // Long prose & banners
    "UFI103S-410 Web Shell (root@Debian 12 aarch64) 已就绪。 支持纯无线 HTTP 维护（棒子插插座即可运维），亦支持 CLI Agent（ufi-agent）直接调用本机脚本与配置。 支持 cd 目录保持、↑/↓ 历史命令；内置硬件安全护栏自动拦截 /sys/class/leds/mmc0:: 与 /sys/kernel/debug/regmap/*。":
      "UFI103S-410 Web Shell (root@Debian 12 aarch64) is ready. Supports wireless HTTP maintenance and CLI Agent (ufi-agent). Keeps cd state and ↑/↓ history; built-in guardrails block /sys/class/leds/mmc0:: and /sys/kernel/debug/regmap/*.",
    "。在当地仍有 2G/3G 信号时可自动挂断并推送来电号码；若当地已清退 2G/3G（纯 VoLTE），建议在运营商侧开启「漏话提醒短信」，漏接来电将经由 4G 短信渠道秒级触发转发。":
      ". Auto-reject and push works where 2G/3G CS coverage exists. In VoLTE-only areas, enable carrier missed-call SMS alerts so missed calls are forwarded over 4G SMS.",
    "点击上方按钮立即采集 OpenAI / DeepMind / Hugging Face / MIT Tech Review / Hacker News 并生成摘要...":
      "Click a button above to fetch OpenAI / DeepMind / Hugging Face / MIT Tech Review / Hacker News and generate a digest...",
    "支持随时在「AI Agent」里直接下令（如：“给 QQQM 加一个低于 260 报警”、“把 NVDA 加入走势图”），也可在此直接编辑 JSON。":
      "Instruct the AI Agent anytime (e.g. \"Add a QQQM alert below 260\", \"Add NVDA to charts\"), or edit JSON directly here.",
    "{{content}} 来源: {{sender}} 运营商: {{operator}} ({{sim_iccid}}) 时间: {{time}}":
      "{{content}} From: {{sender}} Carrier: {{operator}} ({{sim_iccid}}) Time: {{time}}",
    "点击「立即拉取并推邮件」获取 QQQM、SPYM、BTC、ETH 纯代码交互式 SVG 曲线及 SGOV 除息倒计时...":
      "Click \"Fetch & Email\" to load pure-SVG charts for QQQM, SPYM, BTC, ETH and the SGOV ex-dividend countdown...",
    "方式 A：整行粘贴浏览器 Cookie（自动提取 SESSDATA / bili_jct / DedeUserID）":
      "Option A: Paste full browser Cookie header (auto-extracts SESSDATA / bili_jct / DedeUserID)",
    "自定义放行 / 拦截规则（如 @@||example.com^ 放行，||ad.site.com^ 拦截）":
      "Custom allow / block rules (e.g. @@||example.com^ to allow, ||ad.site.com^ to block)",
    "纯 4G 随身 WiFi 热点模式（始终发射热点 192.168.68.1 · 可选共享蜂窝流量）":
      "Standalone 4G Hotspot Mode (always broadcasts 192.168.68.1 · optional cellular sharing)",
    "智能连上级 WiFi + 断网自动回退热点（保号转发首选 · 短按 Reset 2s 强开热点）":
      "Smart Upstream WiFi + AP Fallback (recommended · short-press Reset 2s to force AP)",
    "登录(+5) + 观看动态视频(+5) + 分享(+5) + 投币(+50) + 直播/漫画签到":
      "Login (+5) + Watch (+5) + Share (+5) + Coin (+50) + Live / Manga Check-in",
    "启用智能动态温控（空闲 ≤800MHz 低温护卡，跑流自动睿频 1GHz，>72°C 降频）":
      "Enable smart thermal control (≤800MHz idle, 1GHz burst on load, throttle >72°C)",
    "加密上游 DNS（每行一条，支持 https:// DoH 与 tls:// DoT）":
      "Encrypted upstream DNS (one per line: https:// DoH or tls:// DoT)",
    "提示：广告域名返回 0.0.0.0 / 已拦截，正常域名走加密 DoH 返回真实 IP":
      "Tip: ad domains return 0.0.0.0 / Blocked; normal domains resolve via encrypted DoH",
    "扫描耗时约 20–60 秒，期间会短暂中断蜂窝连接。扫描完毕后可手动指定漫游合作网。":
      "Scanning takes ~20–60s and briefly interrupts cellular service. Pick a partner network once finished.",
    "每日定时发送纯代码 HTML/CSS 走势图邮件（零图片附件开销），平时静默轮询报警":
      "Daily pure HTML/CSS chart digest email (no image attachments) with silent alert polling",
    "点击右上角「重新读取白卡」通过 QMI UIM APDU 扫描当前 eUICC 卡。":
      "Click \"Rescan eUICC\" to read the inserted eUICC card via QMI UIM APDU.",
    "DeepSeek (支持 thinking / reasoning_effort)":
      "DeepSeek (supports thinking / reasoning_effort)",
    "保存 B 站 / 贴吧 Cookie 后，点击上方「全部立即执行」即可实测...":
      "Save Bilibili / Tieba cookies, then click \"Run All Now\" to test...",
    "方式 A：整行粘贴贴吧 Cookie（自动提取 BDUSS / STOKEN）":
      "Option A: Paste full Tieba Cookie header (auto-extracts BDUSS / STOKEN)",
    "与代理清洗共享防跑流量守卫与 /tmp/ufi-heavy.lock 排他锁":
      "Shares cellular guard & /tmp/ufi-heavy.lock with subscription cleaner",
    "开启后 dnsmasq 自动退为纯 DHCP；关闭则无缝恢复系统默认 DNS":
      "When enabled, dnsmasq switches to DHCP-only; disabling restores default DNS",
    "参考 TiebaLite：先用官方一键签完达标贴吧，再慢速逐个补签剩余贴吧":
      "TiebaLite-style: official batch msign first, then slow per-forum fallback",
    "启用 24/7 基带与 QMI 掉线看门狗自愈（掉线自动热重载 MPSS）":
      "Enable 24/7 modem & QMI watchdog (auto MPSS recovery on drop)",
    "切换启用配置后，系统会自动软重启基带并重刷驻网，约 10–15 秒生效。":
      "After switching profiles, the modem soft-restarts and re-registers (~10–15s).",
    "实体 eUICC 白卡芯片信息 (GSMA SGP.22 / lpac)":
      "eUICC Chip Info (GSMA SGP.22 / lpac)",
    "收件人号码（国际短信带 + 国家码，如 +44... / +86...）":
      "Recipient number (include + country code, e.g. +44... / +86...)",
    "自动化配置自动快照 (/opt/ufi-automations Git)":
      "Automation Config Snapshots (/opt/ufi-automations Git)",
    "自定义置顶规则（每行一条，直连和拦截保留，代理统一跟随「🚀 节点选择」）":
      "Custom pinned rules (one per line; DIRECT/REJECT kept, proxy routes via node group)",
    "与签到/订阅清洗共享省流保护与 /tmp/ufi-heavy.lock":
      "Shares cellular guard & /tmp/ufi-heavy.lock with check-in and cleaner",
    "基带支持标准 2G/3G 电路域语音（QMI Voice 2.1），但":
      "The modem supports standard 2G/3G CS voice (QMI Voice 2.1), but ",
    "海外权威信源直连失败时自动借瞬时代理拉取，低 Token 摘要直推邮箱":
      "Auto-falls back to on-demand proxy when feeds are unreachable; emails low-token summary",
    "解锁（Gem / GPT / Cla / NF / Goo / GH）":
      "Unlock (Gem / GPT / Cla / NF / Goo / GH)",
    "通过已配置的 SMTP 邮箱发送纯代码趋势图与 SGOV 除息简报":
      "Send pure-code trend charts & SGOV ex-dividend digest via SMTP",
    "API Key（仅存本机 SQLite，编辑留空则保留已存密钥）":
      "API Key (stored locally in SQLite; leave blank to keep existing)",
    "永久禁流 ICCID 黑名单（每行一个，无论是否漫游均锁死流量）":
      "Always-block ICCID list (one per line; blocks data even on home net)",
    "机身三色 RGB LED 指示灯（纯数字开关，不支持渐变调光）":
      "RGB Status LED (digital on/off channels, no PWM dimming)",
    "检测到国际漫游状态自动禁止/切断移动数据，防止产生漫游流量费用":
      "Auto-blocks mobile data while roaming to prevent unexpected roaming charges",
    "清洗结果节点全览（FlClash 卡片命名预览 & 解锁矩阵）":
      "Cleaned Nodes Overview (card names & unlock matrix)",
    "仅锁 Band 3 (1800MHz 移动/联通/电信主力)": "Band 3 only (1800MHz primary FDD)",
    "启用 DNSSEC 校验（国内部分域名可能不兼容，默认关闭）":
      "Enable DNSSEC validation (off by default for compatibility)",
    "定时调度、并发与 GitHub Secret Gist 配置":
      "Schedule, Concurrency & GitHub Secret Gist",
    "挂断延迟（毫秒，建议 300–800ms 确保读取主叫号码）":
      "Reject delay (ms, 300–800ms recommended to capture caller ID)",
    "Bilibili 每日 65 经验配置（2026 WBI）": "Bilibili Daily 65-EXP (2026 WBI)",
    "LTE 硬件频段锁定 (FDD B1 / B3 / B5)": "LTE Band Lock (FDD B1 / B3 / B5)",
    "夜间自动熄灭指示灯（室内夜间防光污染，高温红灯告警仍保留）":
      "Auto-off LED at night (thermal red alert still overrides)",
    "检测到走 SIM 流量或开热点时跳过定时任务，防止偷跑流量":
      "Skip scheduled jobs on cellular/hotspot mode to save mobile data",
    "通过「智能转发」已启用的邮箱/Webhook 通道自动通知":
      "Auto-notify via enabled Email / Webhook channels in Forwarding",
    "临时排错时可暂停拦截，仍保留防污染加密上游解析与本地域名":
      "Pause filtering temporarily while keeping DoH/DoT & local rewrites",
    "仅锁 Band 1 (2100MHz 电信/联通容量层)": "Band 1 only (2100MHz capacity)",
    "全频段自动 (B1 + B3 + B5 + 2G/3G)": "Auto All Bands (B1 + B3 + B5 + 2G/3G)",
    "绿灯省眼信标（每 4 秒轻闪 1 下 · 室内低存在感）":
      "Green Beacon (1 soft blink every 4s · low glare)",
    "800 MHz（低温挂机推荐 · 空闲 200MHz）": "800 MHz (cool standby · 200MHz idle)",
    "AI 与前沿科技定时简报（低成本 · 模型密钥可热换）":
      "AI & Tech Digest (low-cost · hot-swappable API keys)",
    "API Base URL（中转站请填到域名或 /v1）":
      "API Base URL (domain root or /v1 for compatible relays)",
    "PAT Token（仅 gist 权限，留空保留已存）":
      "PAT Token (gist scope only; blank keeps existing)",
    "仅直连（禁用海外代理兜底 — 区域限定 API 必勾）":
      "Direct only (disable proxy fallback for region-locked APIs)",
    "仅锁 Band 5 (850MHz 电信黄金低频穿墙)": "Band 5 only (850MHz low-band)",
    "定时重启 Cron（留空禁用，如 0 4 * * 0）":
      "Scheduled Reboot Cron (blank to disable, e.g. 0 4 * * 0)",
    "已配置的 AI 服务商（支持随时热换 API Key）":
      "Configured AI Providers (hot-swap keys anytime)",
    "按下方小时列表在 :05 分运行，自动避开深夜睡眠时段":
      "Runs at :05 for the hours below, avoiding overnight quiet hours",
    "近期每日蜂窝流量趋势（硬件 QMI WDS 精确计数）":
      "Daily Cellular Usage (hardware QMI WDS counters)",
    "云端永久订阅（GitHub Gist · 出门可用）":
      "Cloud Subscription (GitHub Secret Gist · anywhere)",
    "摘要模型（推荐 deepseek-chat 最省钱）":
      "Digest Model (deepseek-chat recommended for low cost)",
    "智能 7 色多节奏状态机（推荐 · 含新短信三连闪）":
      "Smart 7-Color State Machine (recommended · SMS triple-flash)",
    "点击上方诊断按钮或发送 AT 指令查看底层输出...":
      "Click a diagnostic button above or send an AT command...",
    "自定义 Webhook (GET/POST/PUT)": "Custom Webhook (GET/POST/PUT)",
    "默认账号 admin / 默认密码 admin123": "Default: admin / admin123",
    "OpenAI / GPT 中转站 (兼容 /v1)": "OpenAI-Compatible Relay (/v1)",
    "含核心风向、重磅动态、前瞻趋势及原始可点击信源清单":
      "Includes key signals, highlights, outlook & clickable source links",
    "派息 / 除息日历（SGOV 等）与纯矢量走势曲线":
      "Dividend / Ex-Date Calendar & Pure-SVG Price Curves",
    "点击右上角「扫描运营商」检索当前区域可用基站网络。":
      "Click \"Scan Networks\" to list nearby carriers.",
    "百度贴吧全吧签到配置（TiebaLite 两段式）":
      "Tieba Full Check-in (TiebaLite 2-stage)",
    "2.4GHz 信道（推荐 1 / 6 / 11）": "2.4GHz Channel (1 / 6 / 11 recommended)",
    "可扩展监控配置（供 AI Agent 直接读写）":
      "Extensible Watch Config (editable by AI Agent)",
    "启用 AdGuard Home 接管 53 端口": "Enable AdGuard Home on Port 53",
    "点击「立即全量清洗并同步」查看详细步骤日志...":
      "Click \"Clean & Sync Now\" to view live logs...",
    "网络工作模式（单射频硬件二选一，支持防失联回退）":
      "Radio Mode (single-radio AP or STA with auto-fallback)",
    "防 DNS 污染（DoH / DoT 加密上游）": "Anti-poisoning DNS (DoH / DoT)",
    "SMTP 邮箱 (SSL / TLS 1.3)": "SMTP Email (SSL / TLS 1.3)",
    "收到来电立即挂断，记录主叫号码并走转发通道推送":
      "Auto-hangup calls, log caller ID & forward via active channels",
    "方式 B：BDUSS（必填，HttpOnly）": "Option B: BDUSS (required, HttpOnly)",
    "方式 B：SESSDATA（HttpOnly）": "Option B: SESSDATA (HttpOnly)",
    "自动分页拉取全部关注吧，单次重试异常，绝不漏吧":
      "Paginates all followed forums with per-item retry",
    "青常亮 / 三连闪：4G 热点 / 收到新短信": "Cyan solid / 3-flash: 4G AP / New SMS",
    "黄慢闪 (0.7s)：无 SIM 卡或基带自愈": "Yellow slow (0.7s): No SIM / Modem heal",
    "Agent 修改配置自动提交，随时可一键回滚": "Auto-commits Agent edits with 1-click rollback",
    "Bootstrap 解析 DNS（每行一条）": "Bootstrap DNS (one per line)",
    "完成后推送战报（及 Cookie 失效告警）": "Send summary report & expired-cookie alerts",
    "每日仅 1 次 · 共享 flock 排他锁": "Once daily · shared flock",
    "每日投币目标（0-5，5 枚满 65 经验）": "Daily coin target (0–5; 5 = full 65 EXP)",
    "紫双闪 / 常亮：AI 任务中 / 漫游硬锁": "Purple 2-flash / solid: AI task / Roam guard",
    "红急闪 (0.14s)：高温告警（穿透熄灯）": "Red fast (0.14s): Thermal alert (overrides night-off)",
    "Mihomo 按需拉起 · 待机 0 MB": "On-demand Mihomo · 0 MB idle",
    "fastest_addr（择优最快 IP）": "fastest_addr (lowest latency IP)",
    "上级 WiFi (STA 零流量转发联网)": "Upstream WiFi (STA, zero cellular data)",
    "信道 11 (2462 MHz · 推荐)": "Channel 11 (2462 MHz · recommended)",
    "短信入库后立即清理卡内缓存（防止卡满拒收）":
      "Delete SMS from SIM after saving (prevents full inbox)",
    "，每小时自动裁剪历史并回溯校准离线时间戳。":
      ", prunes history hourly and reconciles offline timestamps.",
    "Clash / FlClash 订阅链接": "Clash / FlClash Subscription URL",
    "SSH 亦可用 ufi-agent 命令": "Also available via SSH: ufi-agent",
    "拒接后自动记录主叫号码并通过转发引擎推送":
      "Logs caller ID and pushes through forwarding rules",
    "蓝慢闪 (0.9s)：本地热点待机未联网": "Blue slow (0.9s): Local AP offline",
    "STOKEN（选填，增强一键签兼容性）": "STOKEN (optional, improves batch msign)",
    "· 填入路由器 DHCP 首选 DNS": "· Set as router DHCP primary DNS",
    "内容必须包含（逗号分隔或 re:正则）": "Body must include (comma-separated or re:regex)",
    "备选模型（逗号分隔，或保存后一键拉取）": "Models (comma-separated, or fetch online)",
    "多账号管理（支持同时签多个 B 站号）": "Multi-Account (sign multiple Bilibili accounts)",
    "局域网本地订阅（局域网/内网直连秒拉）": "Local LAN Subscription (direct fetch)",
    "数字三色混光 7 色 · 节奏区分状态": "Digital 3-channel RGB (7 colors · rhythm-coded)",
    "最近 DNS 解析与拦截记录（纯内存）": "Recent DNS Queries & Blocks (in-memory)",
    "正在加载 AI Agent 会话...": "Loading AI Agent session...",
    "白名单号码（每行一个，命中不自动挂断）": "Whitelist numbers (one per line, skip auto-reject)",
    "自动 (4G/3G/2G 优先 4G)": "Auto (4G/3G/2G, prefer 4G)",
    "规则 URL（支持国内镜像或代理兜底）": "Filter URL (supports mirror or proxy fallback)",
    "4G 蜂窝 / 热点模式跳过定时拉取": "Skip scheduled fetch on cellular/hotspot",
    "4G 蜂窝 / 热点模式跳过定时签到": "Skip scheduled check-in on cellular/hotspot",
    "load_balance（负载均衡）": "load_balance (round-robin)",
    "parallel（并行查询最快响应）": "parallel (fastest upstream)",
    "不含 VoLTE / IMS 协议栈": "No VoLTE / IMS stack",
    "内存 -- MB · Port 53": "RAM -- MB · Port 53",
    "卡内 eSIM Profile 列表": "eSIM Profiles on eUICC",
    "发件人过滤（逗号分隔或 re:正则）": "Sender filter (comma-separated or re:regex)",
    "尚未运行 · 请先配置 Cookie": "Not run yet · configure cookies first",
    "已连接热点的设备 (DHCP 租约)": "Connected Hotspot Clients (DHCP leases)",
    "机场订阅源（自动解析余量与计费方式）": "Subscription Sources (auto-parses quota & billing)",
    "清洗后节点名（FlClash 显示）": "Cleaned Node Name",
    "登录 UFI-410 Console": "Sign in to UFI-410 Console",
    "AT+CCFC=0,2 (查呼转)": "AT+CCFC=0,2 (Forwarding)",
    "IP 缓存 -- 条（省流防限流）": "IP Cache -- entries (rate-limit safe)",
    "performance（性能优先）": "performance (max clock)",
    "优先调用官方一键签到（msign）": "Use official batch msign first",
    "并发探测槽位（2-8，防 OOM）": "Probe concurrency (2–8, OOM-safe)",
    "开启每日自动拉取与 AI 摘要推送": "Enable daily fetch & AI digest email",
    "当前 4G/热点模式 · 定时静音": "Cellular/AP Mode · Schedules Muted",
    "总查询 -- · 平均 -- ms": "Queries -- · Avg -- ms",
    "热点密码（WPA2 至少 8 位）": "Hotspot Password (WPA2, min 8 chars)",
    "自定义 OpenAI 兼容 API": "Custom OpenAI-Compatible API",
    "自定义本地域名解析（DNS 重写）": "Local Domain Rewrites (Custom DNS)",
    "逐吧防风控间隔（秒，建议 2.0）": "Per-forum delay (s, 2.0 recommended)",
    "重启至 Fastboot 救砖模式": "Reboot to Fastboot Recovery",
    "锁 Band 1 + Band 3": "Lock Band 1 + Band 3",
    "锁 Band 3 + Band 5": "Lock Band 3 + Band 5",
    "400 MHz（极低温保号待机）": "400 MHz (ultra-cool standby)",
    "4G 蜂窝 / 热点模式自动静音": "Auto-mute on cellular / hotspot",
    "powersave（最凉快省电）": "powersave (coolest)",
    "一键签 -- · 逐吧补签 --": "Batch -- · Single --",
    "夜间自动熄灯开始 (HH:MM)": "Night-off Start (HH:MM)",
    "夜间自动熄灯结束 (HH:MM)": "Night-off End (HH:MM)",
    "工作模式 & 本地热点 (AP)": "Radio Mode & Local Hotspot (AP)",
    "月流量上限 (MB, 0=不限)": "Monthly Quota (MB, 0=unlimited)",
    "每日行情邮件时间 (HH:MM)": "Daily Market Email (HH:MM)",
    "生成后推送 HTML 简报至邮箱": "Email HTML digest after generation",
    "短信内容（支持中文与多段长短信）": "Message body (Unicode & multipart SMS supported)",
    "硬币保留底线（低于此数停止投币）": "Min coin reserve (stop spending below)",
    "绿常亮：上级 WiFi 在线健康": "Green solid: Upstream WiFi healthy",
    "账号 UID（自动识别，可留空）": "Account UID (auto-detected if blank)",
    "AdGuard Home 状态": "AdGuard Home Status",
    "PushPlus (微信推送)": "PushPlus (WeChat)",
    "Server酱 (Turbo)": "ServerChan (Turbo)",
    "schedutil（均衡推荐）": "schedutil (balanced)",
    "一键立即执行 & 全局调度策略": "Run Now & Global Schedule Policy",
    "云端 Gist 同步 & 内核": "Cloud Gist Sync & Core",
    "价格/除息静默轮询间隔（分钟）": "Silent Alert Poll Interval (min)",
    "信道 1 (2412 MHz)": "Channel 1 (2412 MHz)",
    "信道 6 (2437 MHz)": "Channel 6 (2437 MHz)",
    "定时小时（逗号分隔，0-23）": "Schedule Hours (comma-separated, 0–23)",
    "底层诊断台 & AT 指令终端": "Diagnostics & AT Terminal",
    "打开原生控制台 (:3000)": "Native Console (:3000)",
    "摘要 AI 服务商（随时可换）": "Digest AI Provider (swappable)",
    "本地订阅 Token（可留空）": "Local Sub Token (optional)",
    "查询无条件呼转 (*#21#)": "Query Forwarding (*#21#)",
    "纯内存查询日志 · 零闪存磨损": "In-memory query log · zero flash wear",
    "绿色脉搏双闪（lub-dub）": "Green Heartbeat (lub-dub)",
    "聚合订阅输出 & 立即清洗控制": "Output Subscriptions & Run Control",
    "1000 MHz（全速上限）": "1000 MHz (full clock)",
    "内容排除关键词（命中不转发）": "Exclude keywords (skip forwarding)",
    "去广告规则订阅（低内存精选）": "Adblock Filter Lists (low-RAM)",
    "可信 RSS 源与关键词配置": "Trusted RSS Feeds & Keywords",
    "启用 B 站每日定时经验获取": "Enable daily Bilibili check-in",
    "开启每日行情与价格/除息监控": "Enable daily market & alert monitor",
    "接入点名称 (APN) 管理": "Access Point Names (APN)",
    "推理: 中 (medium)": "Reasoning: medium",
    "新增 / 编辑 AI 服务商": "Add / Edit AI Provider",
    "查询话费余额（零流量消耗）。": "to check balance (zero mobile data).",
    "每日执行时间 (HH:MM)": "Daily Run Time (HH:MM)",
    "每日推送时间 (HH:MM)": "Daily Push Time (HH:MM)",
    "空闲/待机 CPU 频率上限": "Idle / Standby CPU Cap",
    "立即清理缓存 & 校准时间戳": "Trim Cache & Sync Clock",
    "绿灯 WiFi 收发活动闪烁": "Green WiFi Activity Blink",
    "设备标识名（出现在转发标题）": "Device Name (shown in alert titles)",

    // Navigation & section titles
    "AI Agent & 终端": "AI Agent & Shell",
    "AI 模型与 API 密钥": "AI Models & API Keys",
    "AT+CNUM (本机号)": "AT+CNUM (Own #)",
    "Bark (iOS 推送)": "Bark (iOS Push)",
    "Bilibili 今日经验": "Bilibili Daily EXP",
    "上级 WiFi (STA)": "Upstream WiFi (STA)",
    "住宅 IP / 纯净度缓存": "IP / Purity Cache",
    "关闭（最省额度 · 推荐）": "Off (lowest cost)",
    "摘要 & Token 消耗": "Summary & Tokens",
    "服务控制 & 实时解析测试": "Service Control & DNS Test",
    "直播 -- · 漫画 --": "Live -- · Manga --",
    "系统偏好、智能温控与看门狗": "Preferences, Thermal & Watchdog",
    "钉钉机器人 Webhook": "DingTalk Webhook",
    "闪存免磨损留存、密码与救砖": "Retention, Password & Recovery",
    "飞书机器人 Webhook": "Feishu Webhook",
    "IP 纯净度缓存（小时）": "IP Purity Cache (hours)",
    "USSD 运营商快捷服务": "USSD Carrier Services",
    "仅看 Gemini 解锁": "Gemini Unlock Only",
    "仅跑 B 站 65 经验": "Run Bilibili Only",
    "余额查询 (*100#)": "Balance (*100#)",
    "副账号 SESSDATA": "Alt SESSDATA",
    "副账号 bili_jct": "Alt bili_jct",
    "启用百度贴吧每日全吧签到": "Enable daily Tieba check-in",
    "固定白色常亮（三色全开）": "Solid White (R+G+B)",
    "局域网 DNS 接入地址": "LAN DNS Endpoint",
    "已保存的上级 WiFi：": "Saved Upstream WiFi:",
    "按时付费（显示剩余天数）": "Time-based (days left)",
    "按量付费（显示剩余流量）": "Quota-based (traffic left)",
    "推理: 高 (high)": "Reasoning: high",
    "查行情与 SGOV 配置": "Check Market Config",
    "累计查询 / 去广告拦截": "Total Queries / Blocked",
    "红蓝交替：转发队列待重试": "Red/Blue alt: Forward retry queue",
    "MCC/MNC（可选）": "MCC/MNC (optional)",
    "SIM/eSIM 切换": "SIM / eSIM Switch",
    "USB 网卡固定 IP": "USB Gadget Static IP",
    "关闭 SIM (隐身)": "SIM Off (Stealth)",
    "出口 IP / 纯净度": "Exit IP / Purity",
    "固定紫色常亮（红+蓝）": "Solid Purple (R+B)",
    "固定青色常亮（绿+蓝）": "Solid Cyan (G+B)",
    "固定黄色常亮（红+绿）": "Solid Yellow (R+G)",
    "基准 CPU 调频策略": "CPU Governor",
    "定时推送与告警轮询策略": "Schedule & Alert Polling",
    "导出配置备份 JSON": "Export Backup JSON",
    "待发 0 · 已发 0": "Pending 0 · Sent 0",
    "推理: 低 (low)": "Reasoning: low",
    "支持国际漫游保号卡发送": "International roaming SIMs can send ",
    "新增 / 编辑转发规则": "Add / Edit Rule",
    "新增 / 编辑转发通道": "Add / Edit Channel",
    "新密码（至少 6 位）": "New Password (min 6 chars)",
    "更新规则（含代理兜底）": "Update Lists (proxy fallback)",
    "未来定时脚本与任务预告": "Upcoming Scheduled Jobs",
    "每日行情 & 除息监控": "Market & Ex-Dividend Monitor",
    "满 Lv.6 自动停投": "Stop coins at Lv.6",
    "热点名称 (SSID)": "Hotspot Name (SSID)",
    "移动流量监控与限额保护": "Mobile Data & Quota Guard",
    "立即开启 SIM 收信": "Enable SIM for SMS",
    "自动识别（按到期时间）": "Auto-detect (by expiry)",
    "超额自动断网并推送告警": "Auto-cut data & alert on quota",
    "近三天汇总 (72h)": "Past 3 Days (72h)",
    "2. 转发规则与模板": "2. Rules & Templates",
    "3. 发送队列与日志": "3. Queue & Logs",
    "GitHub 用户名": "GitHub Username",
    "中 (medium)": "medium",
    "今日前沿 (24h)": "Today (24h)",
    "保活心跳间隔（小时）": "Heartbeat Interval (hours)",
    "启用自动拒接所有来电": "Auto-reject all incoming calls",
    "基带与 SIM 详情": "Modem & SIM Details",
    "完全熄灭（零光污染）": "Off (dark)",
    "尚未清洗或无匹配节点": "Not cleaned yet or no matches",
    "建议 ≤ 20 万条": "≤ 200k rules rec.",
    "推理: 关闭(省流)": "Reasoning: off",
    "添加 / 更新订阅源": "Add / Update Subscription",
    "生成今日 (24h)": "Digest (24h)",
    "硬件、温控与闪存健康": "Hardware, Thermal & Flash",
    "运营商扫描与手动选网": "Network Scan & Manual Select",
    "隐藏 SSID 广播": "Hide SSID Broadcast",
    "0 字 · 1 条": "0 chars · 1 SMS",
    "AI 科技前沿简报": "AI & Tech Digest",
    "B站 每日任务进度": "Bilibili Daily Tasks",
    "WiFi & 热点": "WiFi & Hotspot",
    "内存 / ZRAM": "RAM / ZRAM",
    "发送队列与投递日志": "Delivery Queue & Logs",
    "扫描附近 WiFi": "Scan Nearby WiFi",
    "服务 / 守护进程": "Service / Daemon",
    "来电自动拒接并转发": "Auto-Reject & Forward Calls",
    "来电记录上限（条）": "Max Call Logs",
    "流量统计保留（天）": "Traffic History (days)",
    "生成近三天并推邮箱": "3-Day Digest & Email",
    "短信保留上限（条）": "Max SMS Records",
    "移动网络 & 流量": "Cellular & Data",
    "移动网络与频段锁定": "Network Mode & Band Lock",
    "立即全量清洗并同步": "Clean & Sync Now",
    "立即同步基带新短信": "Sync Modem SMS",
    "管理热点 (AP)": "Local Hotspot (AP)",
    "行情与 AI 研报": "Markets & AI Digest",
    "计划任务 / 脚本": "Scheduled Job / Script",
    "转发日志上限（条）": "Max Forward Logs",
    "连接上级 WiFi": "Connect Upstream WiFi",
    "Gist 文件名": "Gist Filename",
    "MPSS 热恢复": "MPSS Reset",
    "Modem 详情": "Modem Info",
    "Ping 连通性": "Ping Check",
    "TSENS 温度": "TSENS Temp",
    "仅 2G GSM": "2G GSM Only",
    "仅 4G LTE": "4G LTE Only",
    "保存全部签到配置": "Save Check-in Settings",
    "保存全部行情配置": "Save Market Settings",
    "修改价格提醒示例": "Edit Price Alert Example",
    "内核 dmesg": "Kernel dmesg",
    "发送 AT 指令": "Send AT",
    "启用定时心跳汇报": "Enable periodic heartbeat",
    "基带语音边界说明": "Voice Hardware Limitation",
    "将当前卡加入禁流": "Block Current ICCID",
    "开启定时错峰清洗": "Enable scheduled cleaning",
    "开机上线推送通知": "Notify on boot",
    "当前处于漫游状态": "Roaming Detected",
    "推送每日行情邮件": "Email daily market digest",
    "最新生成简报预览": "Latest Digest Preview",
    "服务与进程管理器": "Services & Processes",
    "来电自动拒接配置": "Call Auto-Reject Policy",
    "查 AI 新闻源": "Check RSS Feeds",
    "百度贴吧签到进度": "Tieba Check-in Progress",
    "立即拉取并推邮件": "Fetch & Email",
    "管理 AI 密钥": "AI Keys",
    "错峰定时与防风控": "Schedule & Safety",
    "防漫游硬锁保护中": "Roam Guard Active",
    "1. 转发通道": "1. Channels",
    "AI 洁净解锁": "AI Unlock",
    "DNS 去广告": "DNS Adblock",
    "QQ 邮箱预设": "QQ Mail Preset",
    "WiFi 名称": "WiFi SSID",
    "WiFi 密码": "WiFi Password",
    "eMMC 闪存": "eMMC Flash",
    "上传 (TX)": "Upload (TX)",
    "下载 (RX)": "Download (RX)",
    "低 (low)": "low",
    "保存服务商配置": "Save Provider",
    "保存禁流黑名单": "Save Blocklist",
    "保存自定义规则": "Save Custom Rules",
    "制式 / 频段": "RAT / Band",
    "去广告过滤保护": "Adblock Protection",
    "发送 USSD": "Send USSD",
    "应用热点与模式": "Apply Mode & AP",
    "来电拒接/记录": "Call Reject / Log",
    "正在执行...": "Running...",
    "正在清洗...": "Cleaning...",
    "漫游防扣费硬锁": "Roaming Data Guard",
    "点击复制 IP": "Click to copy IP",
    "点击插入变量：": "Insert variable:",
    "短信 / 来电": "SMS / Calls",
    "编辑并发送短信": "Compose & Send SMS",
    "网卡 & 路由": "Interfaces & Routes",
    "计费 / 余量": "Billing / Quota",
    "超时 180s": "Timeout 180s",
    "运行 / 负载": "Uptime / Load",
    "频率 / 策略": "Clock / Gov",
    "0 个副账号": "0 alt accounts",
    "163 邮箱": "163 Mail",
    "MAC 地址": "MAC Address",
    "QMI 信号": "QMI Signal",
    "Top 进程": "Top Processes",
    "仅 IPv4": "IPv4 Only",
    "仅 IPv6": "IPv6 Only",
    "仅跑贴吧全吧": "Run Tieba Only",
    "代理订阅清洗": "Sub Cleaner",
    "保存 APN": "Save APN",
    "保存上游配置": "Save Upstream",
    "保存来电设置": "Save Call Policy",
    "保存留存策略": "Save Retention",
    "保存简报配置": "Save Digest Config",
    "保存系统设置": "Save System Settings",
    "修改登录密码": "Change Password",
    "全部立即执行": "Run All Now",
    "加载中...": "Loading...",
    "历史清洗记录": "Cleaning History",
    "历史签到记录": "Check-in History",
    "固定红色常亮": "Solid Red",
    "固定绿色常亮": "Solid Green",
    "固定蓝色常亮": "Solid Blue",
    "存活/Gem": "Alive / Gem",
    "实时执行日志": "Live Logs",
    "射频信号参数": "RF Signal Metrics",
    "尚未执行清洗": "Not run yet",
    "已连接客户端": "Connected Clients",
    "开启 SIM": "Enable SIM",
    "当前管理密码": "Current Password",
    "快捷 AT：": "Quick AT:",
    "恢复自动注册": "Auto Register",
    "投币顺带点赞": "Like when coining",
    "新建 APN": "New APN",
    "暂无历史记录": "No history yet",
    "暂无快照记录": "No snapshots yet",
    "暂无执行记录": "No runs yet",
    "暂无查询记录": "No queries yet",
    "暂无签到记录": "No check-in logs yet",
    "暂无重写规则": "No rewrite rules yet",
    "未来 12h": "Next 12h",
    "未来 24h": "Next 24h",
    "未来 48h": "Next 48h",
    "本月蜂窝流量": "Monthly Cellular",
    "来电历史记录": "Call History",
    "每日自动签到": "Daily Check-in",
    "添加过滤规则": "Add Filter",
    "清洗存活节点": "Alive Nodes",
    "生效中的规则": "Active Rules",
    "生效过滤规则": "Active Filter Lists",
    "移动数据拨号": "Mobile Data",
    "等待首次拉取": "Waiting for first fetch",
    "签到实时日志": "Live Check-in Logs",
    "系统健康巡检": "Health Check",
    "超时 30s": "Timeout 30s",
    "超时 90s": "Timeout 90s",
    "运行多行脚本": "Run Script",
    "重新读取白卡": "Rescan eUICC",
    "首选网络制式": "Preferred Network",
    "默认出网接口": "Default WAN",
    "默认采集窗口": "Default Window",
    "IP 协议": "IP Type",
    "IP 地址": "IP Address",
    "上传 TX": "TX",
    "下载 RX": "RX",
    "信号 --": "Signal --",
    "副账号备注": "Alt Label",
    "启用该通道": "Enable channel",
    "回执/错误": "Result / Error",
    "已配置通道": "Configured Channels",
    "当前灯效：": "LED State:",
    "快捷指令：": "Quick:",
    "扫描运营商": "Scan Networks",
    "新增服务商": "Add Provider",
    "服务商名称": "Provider Name",
    "极客工具箱": "System & Toolkit",
    "添加副账号": "Add Account",
    "登录控制台": "Sign In",
    "网卡与路由": "Interfaces & Routes",
    "自动化目录": "Automation Dir",
    "蜂窝与通信": "Cellular & Comms",
    "触发事件：": "Events:",
    "转发与无线": "Forwarding & WiFi",
    "软重启基带": "Soft Reset",
    "运维与开发": "Ops & Dev",
    "运营商/卡": "Carrier / SIM",
    "与纯内存": " & in-memory ",
    "仅 3G": "3G Only",
    "仅检提醒": "Check Alerts",
    "保存规则": "Save Rule",
    "保存通道": "Save Channel",
    "保存配置": "Save Config",
    "保存限额": "Save Quota",
    "信号质量": "Signal",
    "全部地区": "All Regions",
    "刷新日志": "Refresh Logs",
    "协议类型": "Protocol",
    "发送短信": "Send SMS",
    "回滚配置": "Rollback",
    "基带详情": "Modem Info",
    "基站小区": "Cell Info",
    "处理结果": "Action",
    "多行脚本": "Script",
    "定时心跳": "Heartbeat",
    "尚未运行": "Never run",
    "应用制式": "Apply RAT",
    "快捷控制": "Quick Controls",
    "恢复射频": "Radio On",
    "推理深度": "Reasoning",
    "收到短信": "Incoming SMS",
    "智能转发": "Forwarding",
    "服务日志": "Logs",
    "本地域名": "Local Domain",
    "本机号码": "Own Number",
    "机场简称": "Provider Name",
    "来电号码": "Caller",
    "来电拦截": "Call Guard",
    "查询模式": "Query Mode",
    "标题模板": "Title Template",
    "核心服务": "Core Services",
    "正文模板": "Body Template",
    "流量告警": "Quota Alert",
    "测试解析": "Test Lookup",
    "清理缓存": "Trim Cache",
    "清空表单": "Clear Form",
    "漫画签到": "Manga Sign",
    "片上温度": "SoC Temp",
    "直播签到": "Live Sign",
    "短信中心": "SMS Center",
    "短信记录": "SMS History",
    "系统时间": "System Time",
    "系统概览": "System Overview",
    "红蓝交替": "Red/Blue Alt",
    "结束会话": "Cancel",
    "网络增强": "Network Tools",
    "网络拓扑": "Topology",
    "蜂窝驻网": "Cellular",
    "规则名称": "Rule Name",
    "解析目标": "Target IP",
    "触发时间": "Next Run",
    "计费类型": "Billing",
    "设备上线": "Boot",
    "进程负载": "Processes",
    "退出登录": "Sign Out",
    "通道名称": "Channel Name",
    "通道类型": "Type",
    "重启基带": "Reset Modem",
    "重启设备": "Reboot",
    "重置表单": "Reset",
    "锁定频段": "Band Lock",
    "飞行模式": "Airplane",
    "默认模型": "Default Model",
    "30天": "30d",
    "90天": "90d",
    "仪表盘": "Dashboard",
    "倒计时": "Countdown",
    "加载中": "Loading",
    "客户端": "Client",
    "已发送": "Sent",
    "已启用": "Enabled",
    "收件箱": "Inbox",
    "未拨号": "Disconnected",
    "未配置": "Not set",
    "用户名": "Username",
    "紫双闪": "Purple 2x",
    "红急闪": "Red Fast",
    "绿常亮": "Green On",
    "蓝慢闪": "Blue Slow",
    "设备名": "Device",
    "青常亮": "Cyan On",
    "黄慢闪": "Yellow Slow",
    "：本机": ": local ",
    "7天": "7d",
    "事件": "Event",
    "全部": "All",
    "内存": "RAM",
    "刷新": "Refresh",
    "协议": "Type",
    "发送": "Send",
    "取消": "Cancel",
    "合计": "Total",
    "名称": "Name",
    "域名": "Domain",
    "复制": "Copy",
    "密码": "Password",
    "密钥": "Key",
    "尝试": "Tries",
    "平台": "Platform",
    "延迟": "Delay",
    "执行": "Run",
    "搜索": "Search",
    "摘要": "Summary",
    "操作": "Action",
    "日期": "Date",
    "时间": "Time",
    "机场": "Source",
    "条数": "Rules",
    "标题": "Title",
    "校时": "Sync",
    "概览": "Overview",
    "添加": "Add",
    "清屏": "Clear",
    "清空": "Clear",
    "状态": "Status",
    "类型": "Type",
    "结果": "Result",
    "网卡": "Iface",
    "耗时": "Time",
    "自动": "Auto",
    "节点": "Node",
    "触发": "Trigger",
    "转发": "Forward",
    "进程": "Process",
    "退出": "Sign Out",
    "通道": "Channel",
    "灭": "Off",
    "白": "White",

    // Attributes
    "直接用自然语言指挥棒子（如：给 BTC 加一个低于 42000 美元的价格提醒 / 修改每日推送时间 / 排查日志）... Enter 发送，Shift+Enter 换行":
      "Command your dongle in plain language (e.g. \"Add a BTC alert below $42,000\" / \"Change daily digest time\" / \"Check logs\")... Enter to send, Shift+Enter newline",
    "https://api.deepseek.com 或 https://your-relay.com/v1":
      "https://api.deepseek.com or https://your-relay.com/v1",
    "输入 AT 指令，如 AT+CSQ / AT+COPS? / AT+CGDCONT?":
      "Enter AT command, e.g. AT+CSQ / AT+COPS? / AT+CGDCONT?",
    "输入测试域名，如 ad.doubleclick.net / ufi.local":
      "Test domain, e.g. ad.doubleclick.net / ufi.local",
    "从 F12 Network 请求头复制整段 Cookie（留空保留已存）":
      "Paste full Cookie header from DevTools (blank keeps existing)",
    "例: DOMAIN-SUFFIX,example.com,DIRECT": "e.g. DOMAIN-SUFFIX,example.com,DIRECT",
    "粘贴多行 Bash 或 python3 - << 'PY' 脚本...": "Paste multi-line Bash or Python script...",
    "输入 Shell 命令并回车，如 ufi-cli status": "Enter shell command and press Enter (e.g. ufi-cli status)",
    "回滚最近一次 /opt/ufi-automations 修改": "Rollback latest /opt/ufi-automations change",
    "如 DeepSeek 官方 / ChatGPT 中转站": "e.g. DeepSeek API / OpenAI Relay",
    "输入 USSD 代码，如 *100# / *#21#": "USSD code, e.g. *100# / *#21#",
    "如 cmnet / 3gnet / ctlte": "e.g. cmnet / 3gnet / ctlte",
    "10086 或 +8613800138000": "10086 or +447000000000",
    "目标 IP 如 192.168.1.100": "Target IP, e.g. 192.168.1.100",
    "域名如 pc.lan / nas.lan": "Domain, e.g. pc.lan / nas.lan",
    "每行输入一个 19–20 位 ICCID": "One 19–20 digit ICCID per line",
    "如：QQ 邮箱 / PushPlus": "e.g. Primary SMTP / PushPlus",
    "主题：自动跟随日出日落（点击切换）": "Theme: Auto sunrise/sunset (click to cycle)",
    "每行一条 AdGuard 语法规则": "One AdGuard rule per line",
    "ghp_...（已存时留空不改）": "ghp_... (blank keeps saved token)",
    "压缩历史上下文以节省 Token": "Compact history to save tokens",
    "输入要发送的短信内容...": "Type SMS message...",
    "如 OISD Small": "e.g. OISD Small",
    "输入上级 WiFi 密码": "Upstream WiFi password",
    "如 吹雪云 / STC": "e.g. Provider-A",
    "粘贴 SESSDATA": "Paste SESSDATA",
    "粘贴 bili_jct": "Paste bili_jct",
    "32位 hex ID": "32-char hex ID",
    "如 副账号 / 小号": "e.g. Alt Account",
    "搜索号码或正文...": "Search number or text...",
    "留空则局域网免密拉取": "Blank = passwordless LAN access",
    "可选，留空保留已存": "Optional; blank keeps existing",
    "如：全部短信与来电": "e.g. All SMS & Calls",
    "扫描选择或手动输入": "Pick from scan or type SSID",
    "选择 AI 服务商": "Select AI provider",
    "显示/隐藏密码": "Show/hide password",
    "刷新当前页面": "Refresh page",
    "复制云端链接": "Copy cloud URL",
    "复制本地链接": "Copy local URL",
    "如 中国移动": "e.g. Carrier APN",
    "打开导航菜单": "Open menu",
    "清空当前会话": "Clear chat",
    "留空保留已存": "Blank keeps existing",
    "关闭菜单": "Close menu",
    "推理强度": "Reasoning effort",
    "自动读取": "Auto-detect",
    "选择模型": "Select model",
    "在线": "Online",

    // Dynamic JS phrases & labels
    "你好！我可以直接读写棒子上的配置文件、执行安全 Shell 命令并自动 Git 快照。\n例如直接告诉我：「给 QQQM 加一个低于 260 美元的价格提醒」或「把每日行情推送改为早上 8:30」。":
      "Hello! I can edit configs on the dongle, run safe shell commands, and auto-commit Git snapshots.\nTry: \"Add a QQQM price alert below $260\" or \"Change daily market digest to 08:30\".",
    "确定重启进入 lk2nd Fastboot 救砖模式吗？（进入后需连电脑执行 fastboot 或断电重插退出）":
      "Reboot into lk2nd Fastboot recovery mode? (Connect via USB to run fastboot, or replug to exit.)",
    "暂无配置修改快照（Agent 修改 /opt/ufi-automations 下的文件时会自动生成）":
      "No config snapshots yet (auto-created when the Agent edits /opt/ufi-automations).",
    "尚未添加转发通道，请在上方配置邮箱 / Webhook / PushPlus 等通道。":
      "No forwarding channels yet. Add SMTP / Webhook / PushPlus above.",
    "若路由器下发了 IPv6 DNS (RDNSS)，请同时关闭或改指向本机":
      "If your router advertises IPv6 DNS (RDNSS), point it to this device too",
    "确定回滚最近一次 /opt/ufi-automations 配置变更？":
      "Rollback the latest /opt/ufi-automations configuration change?",
    "AdGuard Home 正在为以下客户端提供过滤与防污染解析：":
      "AdGuard Home is actively filtering & encrypting DNS for:",
    "正在通过 QMI APDU 通道读取白卡 eUICC 信息...":
      "Reading eUICC info via QMI APDU...",
    "正在停止 AdGuard Home 并恢复默认 DNS...":
      "Stopping AdGuard Home & restoring default DNS...",
    "正在启动 AdGuard Home 并接管 53 端口...":
      "Starting AdGuard Home on Port 53...",
    "修改热点或网络模式可能导致当前无线连接短暂断开，确认应用？":
      "Changing WiFi mode may briefly drop your connection. Apply now?",
    "，否则手机/Win11 会优先走 IPv6 绕过去广告。":
      ", otherwise IPv6 clients may bypass adblocking.",
    "：开启 FlClash/Clash 时，客户端自带 DNS 会接管域名解析，不会默认经过本机；如需同时生效，请将客户端上游 DNS/直连 DNS 设为":
      ": Proxy clients handle DNS internally; to filter through this device, set the client's upstream/direct DNS to",
    "：登录路由器后台 → LAN/DHCP 设置，将主 DNS 设为":
      ": In router admin → LAN/DHCP, set primary DNS to",
    "：在手机/电脑 WiFi 设置中将 DNS 改为手动":
      ": On phone/PC WiFi settings, set DNS manually to",
    "，然后刷新本页即可看到拦截计数与来源 IP。":
      ", then refresh this page to see block counts and client IPs.",
    "（备用 DNS 留空或填": "(Leave secondary DNS blank or set ",
    "请填写副账号 SESSDATA 和 bili_jct": "Enter alt account SESSDATA and bili_jct",
    "UFI-Agent (Codex 轻量运维模式)": "UFI-Agent (Lightweight Ops Mode)",
    "未检测到 eUICC 白卡或当前卡为普通 SIM": "No eUICC detected (standard SIM inserted)",
    "AI Agent (Codex) & 远程终端": "AI Agent & Remote Shell",
    "正在更新规则（遇墙自动启用清洗代理兜底）...":
      "Updating filter lists (proxy fallback if needed)...",
    "Port 53 当前由 dnsmasq 托管": "Port 53 currently served by dnsmasq",
    "端口 (SSL:465 / TLS:587)": "Port (SSL:465 / TLS:587)",
    "自定义 Headers (JSON，可选)": "Custom Headers (JSON, optional)",
    "Body 模板（留空发送标准 JSON）": "Body Template (blank = standard JSON)",
    "当前启用": "Active",
    "备用": "Standby",
    "待执行": "Scheduled",
    "重启": "Restart",
    "收到": "Inbound",
    "发出": "Outbound",
    "已转发": "Forwarded",
    "已拦截": "Blocked",
    "放行": "Allowed",
    "已推": "Synced",
    "你": "You",
    "智能温控": "Smart Thermal",
    "已校时": "Synced",
    "未校时": "Unsynced",
    "锁 ": "Lock ",
    "NF自": "NF Orig",
    "NF全": "NF Full",
    "Gem区": "Gem Reg",
    "GPT区": "GPT Reg",
    "Cla区": "Cla Reg",
    "定时·ok": "Sched · OK",
    "手动·ok": "Manual · OK",
    "上次：": "Last: ",
    "预计下次除息": "Next Ex-Div",
    "上次除息": "Last Ex-Div",
    "未配置（请在下侧填写 Gist 信息）": "Not set (configure Gist below)",
    "收件人邮箱（逗号分隔，留空发给自己）": "Recipients (comma-separated; blank = self)",
    "每日行情监控 & AI 科技前沿简报": "Market Monitor & AI Tech Digest",
    "白卡内暂无 eSIM Profile": "No eSIM profiles on card",
    "启用 STARTTLS (587)": "Use STARTTLS (587)",
    "BDUSS 已配置 · 等待运行": "BDUSS saved · pending run",
    "eUICC 白卡 eSIM 切换": "eUICC / eSIM Manager",
    "已开启，等待驻网/自动拨号...": "Enabled, waiting for registration...",
    "当前未读取到 SIM ICCID": "SIM ICCID unavailable",
    "正在操作 eUICC 白卡...": "Working with eUICC...",
    "BDUSS+STOKEN 已存": "BDUSS+STOKEN saved",
    "DNS 去广告 & 防污染中心": "DNS Adblock & DoH/DoT",
    "Mihomo 探测运行中...": "Mihomo probing...",
    "尚未配置 B 站 Cookie": "Bilibili cookie not set",
    "机器人 Webhook URL": "Bot Webhook URL",
    "每日自动签到（B站 & 贴吧）": "Daily Check-in (Bilibili & Tieba)",
    "WiFi 热点 & 上级联网": "WiFi Hotspot & Upstream",
    "已安全存储（留空则保持不变）": "Saved securely (blank keeps current)",
    "正在启用漫游防扣费硬锁...": "Enabling roaming data guard...",
    "正在应用防污染加密上游...": "Applying encrypted upstream DNS...",
    "群组编码 Topic（可选）": "Topic / Group ID (optional)",
    "SMTP 授权码 / 密码": "SMTP App Password",
    "已关闭漫游保护（注意资费）": "Roaming guard OFF (watch charges)",
    "暂无局域网设备接入 DNS": "No LAN DNS clients yet",
    "正在在线拉取模型列表...": "Fetching model list...",
    "正在应用频段锁定策略...": "Applying band lock...",
    "正在拨号连接移动数据...": "Connecting mobile data...",
    "确定删除该 AI 服务商？": "Delete this AI provider?",
    "确定移除该 B 站副账号？": "Remove this alt account?",
    "请填写本地域名与目标 IP": "Enter domain and target IP",
    "API 反代地址（可选）": "API Proxy URL (optional)",
    "凭据已配置 · 等待运行": "Credentials saved · pending run",
    "启用 SSL (465)": "Use SSL (465)",
    "尚未配置贴吧 BDUSS": "Tieba BDUSS not set",
    "已拦截 (广告/黑名单)": "Blocked (filter)",
    "扫描中(约30s)...": "Scanning (~30s)...",
    "极客工具箱 & 系统维护": "System & Maintenance Toolkit",
    "正在下载并加载规则...": "Downloading filter list...",
    "正在压缩对话上下文...": "Compacting conversation...",
    "正在应用新热点拓扑...": "Applying WiFi topology...",
    "请填写机场简称与订阅链接": "Enter source name and URL",
    "多机场代理订阅清洗中心": "Subscription Cleaner",
    "尚未配置 AI 服务商": "No AI provider configured",
    "已结束 USSD 会话": "USSD session cancelled",
    "当前未开启移动数据拨号": "Mobile data is off",
    "待填 Base URL": "Missing Base URL",
    "思考与调用工具中...": "Thinking & calling tools...",
    "暂未保存上级 WiFi": "No saved WiFi",
    "来电自动拒接 & 记录": "Call Auto-Reject & Log",
    "正在切换网络制式...": "Switching RAT mode...",
    "正在同步基带短信...": "Syncing modem SMS...",
    "正在执行，请稍候...": "Running, please wait...",
    "正在断开移动数据...": "Disconnecting mobile data...",
    "正在更新规则状态...": "Updating filter rule...",
    "移动网络 & 流量监控": "Cellular & Traffic Monitor",
    "请输入 USSD 代码": "Enter a USSD code",
    "路由器全局生效（推荐）": "Router-wide DNS (recommended)",
    "尚未添加机场订阅链接": "No subscriptions added",
    "暂无蜂窝流量统计数据": "No cellular traffic data",
    "未连接上级 WiFi": "Upstream disconnected",
    "本机未走本地 DNS": "Host DNS not local",
    "请输入号码和短信内容": "Enter number and message",
    "SGP.22 版本": "SGP.22 Version",
    "待填 Cookie": "Missing Cookie",
    "智能 STA 联网": "Smart STA",
    "确定要重启棒子吗？": "Reboot the device now?",
    "离线（仅本地管理）": "Offline (local only)",
    "纯 4G 热点模式": "4G Hotspot Only",
    "请输入规则 URL": "Enter filter URL",
    "BDUSS 已存": "BDUSS saved",
    "Bark 服务器": "Bark Server",
    "SMTP 服务器": "SMTP Host",
    "lpac 未安装": "lpac not installed",
    "单台设备快速测试": "Single-device quick test",
    "可用 NVRAM": "Free NVRAM",
    "待填 BDUSS": "Missing BDUSS",
    "暂无历史清洗记录": "No cleaning history",
    "暂无历史签到记录": "No check-in history",
    "暂无最近查询记录": "No recent queries",
    "暂无本地域名解析": "No local rewrites",
    "暂无蜂窝流量记录": "No traffic records",
    "未扫描到可用网络": "No networks found",
    "输入新备注名称：": "Enter new nickname:",
    "代理订阅清洗": "Sub Cleaner",
    "代理客户端提示": "Proxy Client Tip",
    "启用后自动统计": "Counts once enabled",
    "暂无无线客户端": "No WiFi clients",
    "暂无额外副账号": "No extra accounts",
    "未插卡/无基带": "No SIM / Modem",
    "模型列表已更新": "Model list updated",
    "清洗任务已启动": "Cleaning started",
    "漫游数据未锁定": "Roaming unlocked",
    "确定删除此项？": "Delete this item?",
    "签到任务已启动": "Check-in started",
    "请输入通道名称": "Enter channel name",
    "防漫游硬锁生效": "Roam Guard ON",
    "发送中...": "Sending...",
    "已配置待同步": "Saved · pending sync",
    "执行中...": "Running...",
    "扫描中...": "Scanning...",
    "智能热点回退": "Smart AP Fallback",
    "智能转发引擎": "Forwarding Engine",
    "暂无匹配节点": "No matching nodes",
    "暂无来电记录": "No call logs",
    "暂无短信记录": "No SMS messages",
    "暂无队列记录": "No queue records",
    "未填 Key": "Missing Key",
    "短信收发中心": "SMS Center",
    "(无输出)": "(no output)",
    "发件人邮箱": "From Email",
    "发件显示名": "Sender Name",
    "已同步云端": "Synced to Gist",
    "已放行解析": "Allowed",
    "本机已接管": "Local DNS Active",
    "自定义规则": "Custom Rules",
    "凭据已存": "Credentials saved",
    "压缩完成": "Compacted",
    "国内直连": "Direct Only",
    "手动注册": "Manual Select",
    "执行成功": "Success",
    "提醒检查": "Alert Check",
    "操作失败": "Failed",
    "每日简报": "Daily Digest",
    "测试发送": "Test",
    "登录成功": "Signed in",
    "百度贴吧": "Baidu Tieba",
    "请先登录": "Please sign in",
    "请求方式": "HTTP Method",
    "无历史派息": "No dividend history",
    "尚未生成": "Not generated",
    "已启用": "Enabled",
    "已停用": "Disabled",
    "已删除": "Deleted",
    "已执行": "Done",
    "待拉取": "Pending",
    "搜网中": "Scanning",
    "改备注": "Rename",
    "未安装": "Not installed",
    "运行中": "Running",
    "近三天": "3 Days",
    "今日": "Today",
    "副账号": "Alt",
    "分组": "Group",
    "刚刚": "just now",
    "删除": "Delete",
    "启用": "Enable",
    "回复": "Reply",
    "失败": "Failed",
    "就绪": "Ready",
    "忘记": "Forget",
    "拉取": "Fetch",
    "明亮": "Light",
    "模板": "Template",
    "正常": "OK",
    "空闲": "Idle",
    "编辑": "Edit",
    "选择": "Select",
    "黑暗": "Dark",
    "停": "Off",
    "删": "Del",
    "启": "On",
    "优": "Good",
    "差": "Poor",
    "主账号": "Primary",
    "未启用": "Off",
    "今日已签": "Signed",
    "已推送至 Secret Gist": "Pushed to Secret Gist",
    "已精准更新并自动 Git 快照": "Updated & auto-committed snapshot",
    "自动拒接并推送邮箱": "Auto-rejected & emailed",
    "绿灯常亮 · 上级 WiFi 在线健康": "Green solid · Upstream WiFi healthy",
    "正在检查价格/除息提醒...": "Checking price / ex-dividend alerts...",
    "正在拉取行情并绘制 30 日走势图...": "Fetching quotes & rendering 30d SVG charts...",
    "AI 科技前沿简报已生成并入队推送": "AI Tech Digest generated & queued",
    "行情更新完成": "Market quotes updated",
    "空闲 (0 MB)": "Idle (0 MB)",
    "按需待命 (0 MB)": "On-demand (0 MB)",
    "UFI-Manager Web 主控": "UFI-Manager Web Console",
    "ModemManager 基带": "ModemManager Cellular",
    "NetworkManager 网络": "NetworkManager",
    "Mihomo 代理内核（按需）": "Mihomo Proxy Core (on-demand)",
    "B站 / 贴吧自动签到": "Bilibili / Tieba Check-in",
    "行情与 SGOV 监控": "Market & SGOV Monitor",
    "AI 科技前沿简报": "AI & Tech Digest",
    "AI Agent (Codex)": "AI Agent",
    "代理订阅清洗 (Mihomo)": "Sub Cleaner (Mihomo)",
    "国际漫游保号 APN (漫游慎开)": "Roaming APN (data-guarded)",
    "主接收邮箱 (SMTP SSL)": "Primary Email (SMTP SSL)",
    "全量短信 + 来电 + 告警转发": "All SMS + Calls + Alerts",
    "anti-AD (中文主力去广告)": "anti-AD (primary filter)",
    "每日行情简报推送完成": "Daily market digest sent",
    "DeepSeek 官方": "DeepSeek Official",
    "OpenAI / GPT 中转站": "OpenAI / GPT Relay",
    "今日 24h": "Today 24h",
    "漫游中": "Roaming",
    "已驻网": "Registered",
    "未注册": "No Service",
    "已连接": "Connected",
    "未连接": "Disconnected",
    "离线": "Offline",
    "常亮": "Solid",
    "闪烁": "Blink",
    "慢闪": "Slow Blink",
    "双闪": "Double Flash",
    "三连闪": "Triple Flash",
    "急闪": "Fast Flash",
    "熄灭": "Off",
    "纯手动": "Manual",
    "自动跟随日出日落": "Auto sunrise/sunset",
    "当前": "now",
    "昨天": "Yesterday",
    "明天": "Tomorrow",
    "今天": "Today",
  };

  // Ordered regex patterns for dynamic strings, status badges, units, and progress logs
  var PATTERNS = [
    [/^AdGuard Home 服务与 (\d+) 条规则均正常，但手机\/电脑尚未把 DNS 指向 (.+)$/, "AdGuard Home and $1 rules are healthy, but clients are not yet using $2"],
    [/^确定切换到 eSIM \(([^)]+)\) 吗？切换后基带将自动刷新注册（约 12 秒）。$/, "Switch to eSIM ($1)? Modem will re-register (~12s)."],
    [/^正在发送 USSD \[([^\]]+)\]，请稍候 \(约 3-15 秒\)\.\.\.$/, "Sending USSD [$1], please wait (~3–15s)..."],
    [/^主题：自动跟随日出日落（今日 ([^–-]+)[–-]([^，,]+)，当前([^）]+)）$/, "Theme: Auto sunrise/sunset (today $1–$2, $3)"],
    [/^主题：手动(.+)模式（点击切换）$/, "Theme: Manual $1 (click to toggle)"],
    [/^一键签 (\d+) · 逐吧 (\d+) · 失败 (\d+) · \+(\d+)经验$/, "Batch $1 · Single $2 · Failed $3 · +$4 EXP"],
    [/^已加载第 #(\d+) 次清洗日志$/, "Loaded clean run #$1 logs"],
    [/^已加载第 #(\d+) 次签到日志$/, "Loaded check-in run #$1 logs"],
    [/^已执行 (\d+) 次本机工具调用$/, "Executed $1 local tool calls"],
    [/^思考过程 \(Reasoning · (\d+) 字\)$/, "Reasoning ($1 chars)"],
    [/^总查询 ([\d,]+) · 平均 ([\d.]+) ms$/, "Queries $1 · Avg $2 ms"],
    [/^IP 纯净度缓存 (\d+) 条（(\d+)h）$/, "IP cache $1 entries ($2h)"],
    [/^已接管 (\d+) 台局域网设备$/, "Serving $1 LAN client(s)"],
    [/^信号 (\d+)% · 信道 (\d+) · (.+)$/, "Signal $1% · Ch $2 · $3"],
    [/^信号 (\d+)%$/, "Signal $1%"],
    [/^CPU ([\d.]+)°C · 基带 ([\d.]+)°C$/, "CPU $1°C · Modem $2°C"],
    [/^基带 ([\d.]+)°C$/, "Modem $1°C"],
    [/^待发 (\d+) · 已发 (\d+) · 失败 (\d+)$/, "Pending $1 · Sent $2 · Failed $3"],
    [/^待发 (\d+) · 已发 (\d+)$/, "Pending $1 · Sent $2"],
    [/^登(\S+) · 观(\S+) · 享(\S+) · 币(\d+)\/5$/, "L:$1 · W:$2 · S:$3 · C:$4/5"],
    [/^直播: (.+) · 漫画: (.+)$/, "Live: $1 · Manga: $2"],
    [/^运营商 ([^ (]+) \(([^)]+)\)。$/, "Carrier $1 ($2). "],
    [/^运营商: (.+) · ICCID:$/, "Carrier: $1 · ICCID:"],
    [/^正在连接上级 WiFi \[([^\]]+)\]\.\.\.$/, "Connecting to WiFi [$1]..."],
    [/^正在向 (.+) 注册网络\.\.\.$/, "Registering on $1..."],
    [/^正在向 127\.0\.0\.1:53 查询 (.+) \.\.\.$/, "Querying 127.0.0.1:53 for $1 ..."],
    [/^确定删除 (.+) -> (.+)？$/, "Delete $1 -> $2?"],
    [/^确定删除规则「(.+)」？$/, "Delete rule \"$1\"?"],
    [/^编辑服务商：(.+)$/, "Edit Provider: $1"],
    [/^已复制: (.+)$/, "Copied: $1"],
    [/^标题: (.+)$/, "Title: $1"],
    [/^错误: (.+)$/, "Error: $1"],
    [/^测试失败: (.+)$/, "Test failed: $1"],
    [/^USSD 返回: (.+)$/, "USSD: $1"],
    [/^已连接 \(([^:]+): ([^)]+)\)$/, "Connected ($1: $2)"],
    [/^(.+) · 内存 ([\d.]+) MB · Port 53$/, "$1 · RAM $2 MB · Port 53"],
    [/^(.+) \(STA 占用 · 访问 http:\/\/ufi\.local\)$/, "$1 (STA active · http://ufi.local)"],
    [/^([\d.]+)\/([\d.]+) MB \(余 ([\d.]+) MB\)$/, "$1/$2 MB ($3 MB free)"],
    [/^(\d+) 字 · (\d+) 条$/, "$1 chars · $2 SMS"],
    [/^(\d+) 个副账号$/, "$1 alt account(s)"],
    [/^(\d+) 个 Gem$/, "$1 Gem"],
    [/^(\d+) 个住宅$/, "$1 Res."],
    [/^(\d+) 台$/, "$1 client(s)"],
    [/^(\d+)\/(\d+) 账号$/, "$1/$2 accts"],
    [/^(\d+) \/ (\d+) 吧$/, "$1 / $2 forums"],
    [/^全部地区 \((\d+)\)$/, "All Regions ($1)"],
    [/^复制验证码\s+(.+)$/, "Copy OTP $1"],
    [/^\[锁 (.+)\]$/, "[Lock $1]"],
    [/^(.*)\[锁 ([^\]]+)\](.*)$/, "$1[Lock $2]$3"],
    [/^(.*)\[已校时\](.*)$/, "$1[Synced]$2"],
    [/^(.*)\[未校时\](.*)$/, "$1[Unsynced]$2"],
    [/^(\d+)天\s*(\d+)小时\s*(\d+)分\s*·\s*Load\s+(.+)$/, "$1d $2h $3m · Load $4"],
    [/^(\d+)天\s*(\d+)小时\s*(\d+)分$/, "$1d $2h $3m"],
    [/^上次除息\s+([0-9-]+)\s+\(([^)]+)\)\s*·\s*预计下次除息$/, "Last ex-div $1 ($2) · Est. next ex-div"],
    [/^·\s*上次除息\s+([0-9-]+)\s+\(([^)]+)\)\s*·\s*预计下次除息$/, "· Last ex-div $1 ($2) · Est. next ex-div"],
    [/^上次：(.+)$/, "Last: $1"],
    [/^定时·(.+)$/, "Sched · $1"],
    [/^手动·(.+)$/, "Manual · $1"],
    [/^([A-Za-z]+)自$/, "$1 Orig"],
    [/^([A-Za-z]+)全$/, "$1 Full"],
    [/^([A-Za-z]+)区$/, "$1 Reg"],
    [/^(.+)\s*\(([^·)]+)\s*·\s*智能温控\)$/, "$1 ($2 · Smart Thermal)"],
    [/^(.+) \((\d+)模型\)$/, "$1 ($2 models)"],
    [/^自动·(.+)$/, "Auto·$1"],
    [/^(\d+)自$/, "$1 self"],
    [/^(\d+)区$/, "$1 reg"],
    [/^([^:]+):失败$/, "$1:fail"],
    [/^(\d+) 邮箱转发$/, "$1 email fwd"],
    [/^(.+) -> (.+) \| IP: (.+) \| 耗时 ([\d.]+) ms$/, "$1 -> $2 | IP: $3 | $4 ms"],
    [/^(.+)（耗时 ([\d.]+)s）$/, "$1 ($2s)"],
    [/^(.+) · 负载 (.+)$/, "$1 · Load $2"],
    [/^今天 (\d\d:\d\d)$/, "Today $1"],
    [/^明天 (\d\d:\d\d)$/, "Tomorrow $1"],
    [/^(\d+)小时\s*(\d+)分后$/, "in $1h $2m"],
    [/^(\d+)小时后$/, "in $1h"],
    [/^(\d+)分钟后$/, "in $1m"],
    [/^(\d+)分后$/, "in $1m"],
    [/^(\d+)秒后$/, "in $1s"],
    [/^(\d+)天\s*(\d+)小时$/, "$1d $2h"],
    [/^(\d+)小时\s*(\d+)分$/, "$1h $2m"],
    [/^(\d+)分$/, "$1m"],
    [/^(\d+)天前$/, "$1d ago"],
    [/^(\d+)小时前$/, "$1h ago"],
    [/^(\d+)分钟前$/, "$1m ago"],
    [/^每 (\d+) 分$/, "every $1m"],
    [/^剩\s*(\d+)\s*天$/, "$1d left"],
    [/^剩余\s*([\d.]+\s*[KMGT]?B)$/, "$1 left"],
    [/^距除息\s*(\d+)\s*天$/, "Ex-div in $1d"],
    [/^已执行/, "Executed"],
    [/^(\d+) 天前$/, "$1d ago"],
    [/^(\d+) 小时前$/, "$1h ago"],
    [/^(\d+) 分钟前$/, "$1m ago"],
    [/^(\d+) 秒前$/, "$1s ago"],
    [/^内存 ([\d.]+) MB$/, "RAM $1 MB"],
    [/^([\d.]+) 天$/, "$1 days"],
    [/^(\d+) 条$/, "$1 items"],
    [/^发送 (.+) \.\.\.$/, "Sending $1 ..."],
    [/^副账号 #(\d+)$/, "Alt #$1"],
    [/^机场 ([A-Z0-9]+) \((按量)\)$/, "Source $1 (Quota)"],
    [/^机场 ([A-Z0-9]+) \((包年)\)$/, "Source $1 (Annual)"],
    [/^机场 ([A-Z0-9]+)$/, "Source $1"],
    [/^(\d+) 分钟$/, "$1 min"],
    [/^(\d+) 小时$/, "$1 hr"],
    [/^未启用$/, "Disabled"],
    [/^已开启$/, "Enabled"],
    [/^已关闭$/, "Disabled"],
    [/^未开启$/, "Off"],
    [/^已安装$/, "Installed"],
    [/^已暂停$/, "Paused"],
    [/^保护中$/, "Active"],
    [/^在线$/, "Online"],
    [/^待机$/, "Standby"],
    [/^等待$/, "Waiting"],
    [/^成功$/, "OK"],
    [/^跳过$/, "Skipped"],
    [/^警告$/, "Warn"],
    [/^高$/, "high"],
    [/^中$/, "medium"],
    [/^低$/, "low"],
    [/^关$/, "off"],
  ];

  // Fallback token replacement inside composite strings (only invoked when exact/pattern miss)
  var INLINE_MAP = [
    ["未拨号", "Disconnected"],
    ["已连接", "Connected"],
    ["未连接", "Disconnected"],
    ["已驻网", "Registered"],
    ["漫游中", "Roaming"],
    ["未注册", "No Service"],
    ["运行中", "Running"],
    ["空闲", "Idle"],
    ["在线", "Online"],
    ["离线", "Offline"],
    ["成功", "OK"],
    ["失败", "Failed"],
    ["正常", "OK"],
    ["超时", "Timeout"],
    ["禁用", "Disabled"],
    ["启用", "Enabled"],
    ["已停用", "Disabled"],
    ["已启用", "Enabled"],
    ["未配置", "Not set"],
    ["加载中", "Loading"],
    ["无输出", "no output"],
    ["天前", "d ago"],
    ["小时前", "h ago"],
    ["分钟前", "m ago"],
    ["秒前", "s ago"],
    ["小时后", "h"],
    ["分钟后", "m"],
    ["分后", "m"],
    ["今天", "Today"],
    ["明天", "Tomorrow"],
    ["昨天", "Yesterday"],
    ["信号", "Signal"],
    ["内存", "RAM"],
    ["温度", "Temp"],
    ["基带", "Modem"],
    ["信道", "Ch"],
    ["负载", "Load"],
    ["耗时", "Time"],
    ["合计", "Total"],
    ["上传", "TX"],
    ["下载", "RX"],
    ["剩余", "Left"],
    ["经验", "EXP"],
    ["主账号", "Primary"],
    ["副账号", "Alt"],
    ["自动", "Auto"],
    ["明亮", "Light"],
    ["黑暗", "Dark"],
    ["绿灯常亮", "Green solid"],
    ["绿灯", "Green"],
    ["青灯", "Cyan"],
    ["蓝灯", "Blue"],
    ["紫灯", "Purple"],
    ["黄灯", "Yellow"],
    ["红灯", "Red"],
    ["白灯", "White"],
    ["常亮", "Solid"],
    ["慢闪", "Slow Blink"],
    ["急闪", "Fast Blink"],
    ["双闪", "Double Flash"],
    ["三连闪", "Triple Flash"],
    ["熄灭", "Off"],
    ["上级 WiFi 在线健康", "Upstream WiFi healthy"],
    ["本地热点", "Local AP"],
    ["蜂窝", "Cellular"],
    ["智能温控", "Smart Thermal"],
    ["已校时", "Synced"],
    ["未校时", "Unsynced"],
    ["当前启用", "Active"],
    ["锁 ", "Lock "],
    ["天 ", "d "],
    ["小时 ", "h "],
    ["分 ", "m "],
    ["上次除息", "Last ex-div"],
    ["预计下次除息", "Next ex-div"],
    ["上次：", "Last: "],
  ];

  var origTextMap = new WeakMap();
  var origAttrMap = new WeakMap();
  var currentLang = "zh";
  var observer = null;
  var rafPending = false;
  var isApplying = false;

  function resolveInitialLang() {
    try {
      var m = /[?&]lang=(en|zh)\b/i.exec(window.location.search || "");
      if (m) return m[1].toLowerCase();
      var saved = window.localStorage.getItem(STORE_KEY);
      if (saved === "en" || saved === "zh") return saved;
    } catch (_) {}
    return "zh";
  }

  function translateCore(str) {
    if (!str || !CJK_RE.test(str)) return str;
    var lead = (str.match(/^\s*/) || [""])[0];
    var trail = (str.match(/\s*$/) || [""])[0];
    var trimmed = str.trim().replace(/\s+/g, " ");
    if (!trimmed) return str;

    if (Object.prototype.hasOwnProperty.call(ZH_TO_EN, trimmed)) {
      return lead + ZH_TO_EN[trimmed] + trail;
    }
    for (var i = 0; i < PATTERNS.length; i++) {
      var pat = PATTERNS[i][0];
      if (pat.test(trimmed)) {
        return lead + trimmed.replace(pat, PATTERNS[i][1]) + trail;
      }
    }
    // Split composite badges on middot or pipe
    if (trimmed.indexOf(" · ") >= 0) {
      var parts = trimmed.split(" · ").map(function (p) { return translateCore(p); });
      var joined = parts.join(" · ");
      if (joined !== trimmed) {
        if (!CJK_RE.test(joined)) return lead + joined + trail;
        trimmed = joined;
      }
    }
    // Inline partial fallback for dynamic prose/logs
    var out = trimmed;
    for (var j = 0; j < INLINE_MAP.length; j++) {
      if (out.indexOf(INLINE_MAP[j][0]) >= 0) {
        out = out.split(INLINE_MAP[j][0]).join(INLINE_MAP[j][1]);
      }
    }
    // Clean duplicate spaces introduced by replacements
    out = out.replace(/  +/g, " ");
    return lead + out + trail;
  }

  function isSkippedElement(el) {
    if (!el || el.nodeType !== 1) return false;
    var tag = el.tagName;
    if (SKIP_TAGS[tag] && tag !== "TEXTAREA") return true;
    var cur = el;
    while (cur && cur.nodeType === 1) {
      if (cur.getAttribute && cur.getAttribute("data-i18n-skip") === "1") return true;
      var id = cur.id;
      if (id === "termOutput" || id === "subProgLog" || id === "ckProgLog" || id === "btnTopLang") return true;
      cur = cur.parentNode;
    }
    return false;
  }

  function translateTextNode(node, lang) {
    var parent = node.parentNode;
    if (!parent || parent.nodeType !== 1 || parent.tagName === "TEXTAREA" || isSkippedElement(parent)) return;
    if (lang === "zh") {
      if (origTextMap.has(node)) {
        var orig = origTextMap.get(node);
        if (node.nodeValue !== orig) node.nodeValue = orig;
      }
      return;
    }
    var curVal = node.nodeValue;
    if (!curVal) return;
    if (!origTextMap.has(node)) {
      if (!CJK_RE.test(curVal)) return;
      origTextMap.set(node, curVal);
    } else if (CJK_RE.test(curVal) && curVal !== origTextMap.get(node)) {
      // Dynamic JS updated the node with fresh Chinese text -> refresh baseline!
      origTextMap.set(node, curVal);
    }
    var src = origTextMap.get(node);
    var next = translateCore(src);
    if (next !== curVal) node.nodeValue = next;
  }

  function translateAttrs(el, lang) {
    if (!el || el.nodeType !== 1 || isSkippedElement(el)) return;
    var rec = origAttrMap.get(el);
    for (var i = 0; i < ATTRS.length; i++) {
      var a = ATTRS[i];
      if (!el.hasAttribute(a)) continue;
      var cur = el.getAttribute(a);
      if (lang === "zh") {
        if (rec && Object.prototype.hasOwnProperty.call(rec, a) && cur !== rec[a]) {
          el.setAttribute(a, rec[a]);
        }
        continue;
      }
      if (!cur) continue;
      if (!rec) {
        rec = {};
        origAttrMap.set(el, rec);
      }
      if (!Object.prototype.hasOwnProperty.call(rec, a)) {
        if (!CJK_RE.test(cur)) continue;
        rec[a] = cur;
      } else if (CJK_RE.test(cur) && cur !== rec[a]) {
        rec[a] = cur;
      }
      var next = translateCore(rec[a]);
      if (next !== cur) el.setAttribute(a, next);
    }
  }

  function walkAndApply(root, lang) {
    if (!root) return;
    isApplying = true;
    try {
      if (root.nodeType === 3) {
        translateTextNode(root, lang);
        return;
      }
      if (root.nodeType === 1) {
        if (isSkippedElement(root)) return;
        translateAttrs(root, lang);
      }
      var walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, null);
      var node;
      while ((node = walker.nextNode())) {
        if (node.nodeType === 3) {
          translateTextNode(node, lang);
        } else if (node.nodeType === 1 && (!SKIP_TAGS[node.tagName] || node.tagName === "TEXTAREA")) {
          translateAttrs(node, lang);
        }
      }
    } finally {
      isApplying = false;
    }
  }

  function updateToggleBtn() {
    var btn = document.getElementById("btnTopLang");
    if (!btn) return;
    btn.textContent = currentLang === "en" ? "中文" : "EN";
    btn.setAttribute("title", currentLang === "en" ? "切换到中文界面" : "Switch UI to English");
  }

  function startObserver() {
    if (observer || !document.body || typeof MutationObserver === "undefined") return;
    observer = new MutationObserver(function (mutations) {
      if (isApplying || currentLang !== "en") return;
      var dirty = false;
      for (var i = 0; i < mutations.length; i++) {
        var m = mutations[i];
        if (m.type === "characterData" && m.target && CJK_RE.test(m.target.nodeValue || "")) {
          dirty = true; break;
        }
        if (m.type === "attributes" && m.target && m.attributeName) {
          var v = m.target.getAttribute && m.target.getAttribute(m.attributeName);
          if (v && CJK_RE.test(v)) { dirty = true; break; }
        }
        if (m.type === "childList" && m.addedNodes && m.addedNodes.length) {
          dirty = true; break;
        }
      }
      if (!dirty || rafPending) return;
      rafPending = true;
      window.requestAnimationFrame(function () {
        rafPending = false;
        if (currentLang === "en" && document.body) {
          walkAndApply(document.body, "en");
        }
      });
    });
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS,
    });
  }

  function stopObserver() {
    if (observer) {
      observer.disconnect();
      observer = null;
    }
  }

  function applyLang(lang, persist) {
    currentLang = lang === "en" ? "en" : "zh";
    document.documentElement.lang = currentLang === "en" ? "en" : "zh-CN";
    if (persist) {
      try { window.localStorage.setItem(STORE_KEY, currentLang); } catch (_) {}
    }
    updateToggleBtn();
    if (currentLang === "en") {
      walkAndApply(document.body, "en");
      startObserver();
    } else {
      stopObserver();
      walkAndApply(document.body, "zh");
    }
  }

  function wrapDialogs() {
    if (typeof window.toast === "function" && !window.toast.__i18nWrapped) {
      var origToast = window.toast;
      var wrappedToast = function (msg, type) {
        return origToast(currentLang === "en" ? translateCore(String(msg || "")) : msg, type);
      };
      wrappedToast.__i18nWrapped = true;
      window.toast = wrappedToast;
    }
    if (typeof window.confirm === "function" && !window.confirm.__i18nWrapped) {
      var origConfirm = window.confirm.bind(window);
      var wrappedConfirm = function (msg) {
        return origConfirm(currentLang === "en" ? translateCore(String(msg || "")) : msg);
      };
      wrappedConfirm.__i18nWrapped = true;
      window.confirm = wrappedConfirm;
    }
    if (typeof window.prompt === "function" && !window.prompt.__i18nWrapped) {
      var origPrompt = window.prompt.bind(window);
      var wrappedPrompt = function (msg, defVal) {
        return origPrompt(currentLang === "en" ? translateCore(String(msg || "")) : msg, defVal);
      };
      wrappedPrompt.__i18nWrapped = true;
      window.prompt = wrappedPrompt;
    }
  }

  window.getUiLang = function () { return currentLang; };
  window.setUiLang = function (lang) { applyLang(lang, true); };
  window.toggleUiLang = function () { applyLang(currentLang === "en" ? "zh" : "en", true); };
  window.__ufiTranslate = translateCore;

  function boot() {
    wrapDialogs();
    var initLang = resolveInitialLang();
    currentLang = initLang;
    document.documentElement.lang = initLang === "en" ? "en" : "zh-CN";
    updateToggleBtn();
    if (initLang === "en") {
      walkAndApply(document.body, "en");
      startObserver();
      // Catch initial async API render pass
      setTimeout(function () { if (currentLang === "en") walkAndApply(document.body, "en"); }, 600);
      setTimeout(function () { if (currentLang === "en") walkAndApply(document.body, "en"); }, 1400);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
