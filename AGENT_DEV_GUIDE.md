# UFI103S-410 AI Agent 自动化扩展与二次开发指南 (`AGENT_DEV_GUIDE.md`)

**简体中文** | [English](docs/en/AGENT_DEV_GUIDE.md)

> **面向读者**：后续接手本项目的 AI Coding Agent（如 **Codex**、**Claude Code**、**Antigravity**、**Cursor** 等）及二次开发者。
> **设计原则**：通过阅读本文档与 [HANDOVER.md](HANDOVER.md)，AI Agent 可通过 **USB 直连** 或 **局域网/热点 HTTP 远程运维 API（设备常插电源无需拔下）** 完成自动化脚本开发、微服务部署与系统维护。

---

发布前用 `git status` 核对新增文件，明确暂存允许发布的新源码。使用 `python -m unittest discover -s tests -v` 和 `python scripts/release.py --check --history` 验证完整克隆。首次初始化脚本会改动引导分区，升级时不要重跑。旧克隆需迁移到清理后的历史。

## 1. 硬件算力、内存与闪存冗余评估（实测数据）

| 资源维度 | 总容量 | 系统常驻占用 | **可供自动化扩展的空闲冗余** | 建议开发边界 |
|---|---|---|---|---|
| **CPU** | 高通骁龙 410 (`MSM8916`) 4 核 ARM Cortex-A53 `aarch64` (`200~1000 MHz`) | 空闲负载仅 `0.05 ~ 0.15` | **约 85%~95% 算力冗余** | 非常适合运行 Python 3.11 异步脚本、Webhook 中转、定时爬虫/签到、Telegram/飞书交互 Bot、轻量 API 服务 |
| **内存 (RAM)** | `512 MB` 物理内存（扣除基带保留后 Linux 可用 `372.7 MB` + `256 MB` LZ4 ZRAM） | 系统 + `ModemManager` + `UFI-Manager` 常驻仅 `~112 MB` | **约 `250 MB` 可用内存 + `256 MB` ZRAM** | 单个后台常驻服务建议控制在 **`30~96 MB` RSS** 以内；优先使用 Python 标准库/`aiohttp`/`sqlite3`/Shell/Go 单二进制，**严禁**部署重型 Node.js 依赖、无头浏览器 (Chromium) 或 JVM |
| **闪存 (eMMC)** | `4 GB` eMMC (`rootfs` 分区 `3.3 GB` ext4) | Debian 12 + 全部固件与工具仅占 `~820 MB` | **约 `2.43 GB` (`2,489 MB`) 剩余空间** | 空间非常充裕；但为保护 eMMC 长期寿命，系统已挂载 `noatime,commit=60` 且 `journald` 设为纯内存 `Storage=volatile`（12MB 上限）。**自动化脚本请将高频临时数据写到 `/tmp` (`tmpfs`)，日志直接输出到 `stdout/stderr` 走内存 journald，避免高频刷写磁盘文件** |

---

## 2. 连接与操控棒子的两种方式（支持插插座纯无线操控！）

### 方式 A：棒子插在墙上插座 / 充电头（纯无线 HTTP API 远程运维）
当棒子未插电脑时：
- 若棒子处于**热点模式**：电脑或 Agent 所在主机连接热点 `UFI-410-Manager`，访问 `http://192.168.68.1`；
- 若设备已连入**局域网上级 WiFi (`STA` 模式)**：在同一局域网下直接访问 `http://ufi.local`（或路由器分配的局域网 IP）；同时设备的 `22` 端口 SSH 同样在局域网开放（`ssh root@ufi.local`）。

**免 SSH 纯 HTTP 远程命令行与文件读写 API**（内置于 `UFI-Manager`）：

1. **获取登录 Token**：
   ```bash
   curl --noproxy '*' -sS -X POST http://ufi.local/api/auth/login \
     -H "Content-Type: application/json" \
     -d '{"username":"admin","password":"<当前Web管理密码，默认admin123>"}'
   # 返回: {"ok":true,"data":{"token":"<BEARER_TOKEN>","username":"admin"}}
   ```
2. **远程执行任意 Root Shell 命令 (`POST /api/system/exec`)**：
   ```bash
   curl --noproxy '*' -sS -X POST http://ufi.local/api/system/exec \
     -H "Authorization: Bearer <BEARER_TOKEN>" \
     -H "Content-Type: application/json" \
     -d '{"cmd":"uname -a && ls -la /opt/ufi-automations","cwd":"/opt/ufi-automations","timeout":60}'
   # 返回: {"ok":true,"data":{"ok":true,"exit_code":0,"stdout":"...","stderr":"","cwd":"/opt/ufi-automations","duration_ms":25}}
   ```
3. **免转义远程读写文件 / 列目录 (`POST /api/system/file`)**：
   - 写脚本（支持 `utf-8` 或 `base64`，`mode` 传十进制权限如 `493` = `0o755`）：
     ```json
     {
       "action": "write",
       "path": "/opt/ufi-automations/hooks/on_event.d/10-custom.py",
       "content": "#!/usr/bin/env python3\n...",
       "encoding": "utf-8",
       "mode": 493
     }
     ```
   - 读文件：`{"action": "read", "path": "/opt/ufi-automations/README.md"}`
   - 列目录：`{"action": "list", "path": "/opt/ufi-automations"}`

### 方式 B：棒子插在电脑 USB 口（固定 IP `192.168.69.1`）
- 免密 SSH：`ssh -i build/keys/ufi_ed25519 root@192.168.69.1`（或密码 `ufi410root`）
- Web API：`http://192.168.69.1`（注意：若宿主机开启了 Clash/Mihomo TUN 虚拟网卡，访问 `192.168.69.1` 或局域网 IP 时请务必加 `--noproxy '*'` 或 Python `urllib.request.ProxyHandler({})`）
- 一键同步核心管理台代码：`python scripts/deploy_ufi_manager.py`

---

## 3. 预置自动化服务端架构 (`/opt/ufi-automations`)

棒子系统内已预先建好标准化目录与隔离守护模板，**无需改动 `/opt/ufi-manager` 核心代码**即可挂载新功能：

```text
/opt/ufi-automations/
├── .git/                             # AI Agent 改配置自动快照提交，支持一键 git revert 回滚
├── README.md                         # 机内英文速查文档
├── config/                           # 面向 AI Agent 读写的声明式 JSON 配置文件目录
│   ├── market_watch.json             # 每日行情标的、走势图开关、价格报警与 SGOV 除息日提醒配置
│   └── news_feeds.json               # AI 科技前沿可信 RSS/Atom 信源与筛选关键词配置
├── hooks/
│   └── on_event.d/                   # 事件驱动钩子目录（放入可执行脚本即自动生效！）
│       └── 00-example.py.sample      # 示例钩子（.sample 后缀默认不执行）
├── services/                         # 常驻后台服务目录（配合 ufi-auto@<name>.service）
│   └── <service_name>/
│       └── run.sh                    # 服务启动入口（chmod +x）
├── jobs/                             # 定时任务脚本目录（配合 /etc/cron.d/ 使用）
└── logs/                             # 仅用于极低频持久化摘要（高频日志请打到 stdout 走内存 journald）
```

### 3.1 事件驱动钩子 (`hooks/on_event.d/`) — 最推荐的轻量扩展方式
每当 `UFI-Manager` 捕获到以下事件时，会自动异步调用 `/opt/ufi-automations/hooks/on_event.d/` 下所有具备可执行权限（`chmod +x` 且不以 `.sample`/`.md`/`.txt` 结尾）的脚本：
- 触发事件类型 (`type` / `$UFI_EVENT_TYPE`)：
  - `sms_in`：收到新短信（例如自动提取指令查话费、短信远控开关、验证码二次分发）
  - `call_in`：收到来电拒接/记录
  - `boot`：设备开机上线
  - `sim_change`：SIM / eUICC eSIM 发生切换
  - `quota_alert`：月流量超限告警
  - `thermal_alert`：芯片过热降频告警
  - `heartbeat`：定时心跳
- 输入数据：
  - **标准输入 (`stdin`)**：完整 JSON，如 `{"device":"UFI103S-410","type":"sms_in","sender":"10086","content":"...","operator":"CMCC","sim_iccid":"...","time":"..."}`
  - **环境变量**：`UFI_EVENT_TYPE`、`UFI_SENDER`、`UFI_CONTENT`、`UFI_OPERATOR`、`UFI_ICCID`
  - 单次执行超时上限：`25 秒`。

### 3.2 常驻后台微服务 (`ufi-auto@<name>.service`)
系统已预装带资源护栏的 systemd 模板 `/etc/systemd/system/ufi-auto@.service`（内置 `MemoryMax=96M`、`CPUQuota=60%`、`Nice=10`、`Restart=on-failure`，绝不会挤占基带和 Web 主控资源）。
新增常驻服务只需 3 步：
1. 创建 `/opt/ufi-automations/services/my_bot/run.sh` 并 `chmod +x`；
2. 执行 `systemctl enable --now ufi-auto@my_bot`；
3. 查看运行状态与内存日志：`systemctl status ufi-auto@my_bot` / `journalctl -u ufi-auto@my_bot -n 50`。

### 3.3 机内快捷桥接命令 (`/usr/local/bin/ufi-cli`)
任何自动化脚本可直接调用 `ufi-cli` 复用 `UFI-Manager` 的通信能力：
- `ufi-cli status` — 输出整机实时状态 JSON（基带、SIM、信号、片上 TSENS CPU/基带温度、WiFi、内存闪存）
- `ufi-cli sms-list 20` — 读取最近 20 条收发短信 JSON
- `ufi-cli send-sms "<号码>" "<内容>"` — 调用基带发送短信并自动写入 SQLite 历史
- `ufi-cli push "<标题>" "<正文>"` — 直接将通知推入 `UFI-Manager` 所有已启用转发通道（邮箱 / Webhook / PushPlus / Bark / Telegram 等，自带指数退避离线重试队列）

### 3.4 全局重任务排他锁与新模块协同（AdGuard Home & 代理清洗中心）
- **全局排他锁 (`/tmp/ufi-heavy.lock`)**：新增任何重型定时任务（如行情监控、AI 晨报、B 站/贴吧签到、代理清洗等）必须使用 `flock /tmp/ufi-heavy.lock`（或 Python `fcntl.flock`）与代理清洗中心串行排队，杜绝并发挤爆 500MB 内存。
- **热点/蜂窝模式静音守卫**：所有非紧急定时脚本开头应检测默认路由是否为 `wwan*`/`rmnet*` 或 `hostapd` 运行中，若是则静默退出避免消耗 SIM 流量（参考 `sub_cleaner.py:_is_on_cellular_or_hotspot()`）。
- **AdGuard Home DNS 中心 (`dns_ctl.py` / `adguardhome.service`)**：原生 ARM64 `v1.0.2` 位于 `/opt/AdGuardHome/AdGuardHome`，配置 `/etc/ufi-manager/AdGuardHome.yaml`，纯内存查询日志 (`file_enabled: false`)，启用时自动在 `dnsmasq` 写 `port=0` 避免 53 端口冲突，规则刷新遇墙自动调用 `subclean.temp_proxy_context()` 代理镜像兜底。
- **多机场代理订阅清洗中心 (`sub_cleaner.py`)**：原生 ARM64 `Mihomo v1.19.35` 位于 `/usr/local/bin/mihomo`，**严禁 24 小时常驻**，仅在清洗期间于 `/tmp/subclean-mihomo` 按需拉起多槽位监听（`17900+`），洗完并通过活节点推送至 GitHub Secret Gist 后立即 `terminate()` 归还全部内存；出口 IP 纯净度缓存于 SQLite `ip_purity_cache` 表（默认 36h TTL），成品保存在 `/var/lib/ufi-manager/subclean/clean.yaml` 并同时通过 `GET /sub/clean.yaml` 与 GitHub Gist Raw 提供订阅。
- **每日自动签到中心 (`checkin_ctl.py`)**：内置百度贴吧（参考 `TiebaLite` 官方 `msign` 一键签 + 逐吧 `c/c/forum/sign` 补签）与 **Bilibili 多账号每日 65 经验**（主账号 + `bili_extra_accounts` 任意数量附加小号，2026 WBI + `buvid3`），每日各执行一次（默认 `07:30` / `07:35`），共享 `/tmp/ufi-heavy.lock` 与热点静音守卫，Cookie 仅存 SQLite `settings` 表并在导出时自动脱敏。
- **内置轻量级 AI Agent (`agent_ctl.py` / `/usr/local/bin/ufi-agent`)**：纯 Python 实现的 Codex 风格本地运维 Agent，支持多服务商热换 API Key、仅大陆直连保护（`direct_only`，防止仅限大陆 IP 访问的中转站误走海外代理）、模型与推理深度选择（`off/low/medium/high`）、5 个安全工具（`run_shell` / `read_file` / `edit_file` / `write_file` / `list_dir`）、`/compact` 压缩与 `/opt/ufi-automations` 自动 Git 快照回滚。HTTP 接口位于 `/api/agent/{status,prefs,providers,chat,compact,reset,rollback}`；SSH 下可直接运行 `ufi-agent "给 QQQM 加一个跌破 260 美元的提醒"` 或交互式 REPL。
- **每日行情纯矢量曲线与价格/除息提醒 (`market_ctl.py`)**：配置存于 `/opt/ufi-automations/config/market_watch.json`（支持 `watchlist`、`alerts` (`below/above/pct_drop/pct_rise`)、`dividend_watch`（如 `SGOV` 月度除息日）），主用新浪美股 + Binance Vision 国内直连（Yahoo + 瞬时 Mihomo 代理兜底），保留 90 天日线数据（零磁盘 PNG、零 Pillow 内存开销），前端纯代码交互式矢量 SVG 渲染、邮件纯 HTML/CSS 走势图推送，默认每日 `08:10` 推邮件、每 30 分钟静默轮询报警。
- **三色 RGB LED 硬件状态机 (`system_ctl.py` / `app.py`)**：`UFI103S_V02` 真实物理 LED 引脚为 **Red=`GPIO 22` (`gpio534`)、Green=`GPIO 21` (`gpio533`)、Blue=`GPIO 20` (`gpio532`)**（当前 `uz801` 内核 DTB 把 `/sys/class/leds/*` 错绑到了未接线的 GPIO 6/7/8）。`system_ctl.py` 直接驱动 `gpio534/533/532`（若更换 `ufi001c` DTB 则自动回落 `/sys/class/leds`，严禁碰 `mmc0::`），支持 7 色混光、双搏心跳/快慢闪/WiFi 闪烁、夜间熄灯及 `POST /api/system/led/test` 试灯。
- **低成本 AI 科技前沿简报 (`news_ctl.py`)**：配置存于 `/opt/ufi-automations/config/news_feeds.json`，采集 OpenAI / DeepMind / Hugging Face / MIT Tech Review / HN / Ars Technica 等可信源（直连遇墙自动走瞬时代理），默认 `08:15` 调用低价可替换 LLM（默认 DeepSeek）生成今日（24h）或近三天（72h）前瞻研报推送邮箱；接口位于 `/api/news/{status,config,run}`。

---

## 4. 硬件红线与安全禁令（接手 Agent 必读！）

1. **严禁触碰 `/sys/class/leds/mmc0::/*`**：本机 Linux `6.4.0-rc4` 内核下读写 `mmc0::` LED 触发器会导致**瞬间内核崩溃重启**（`exec_shell_command` 与 `apply_led_mode` 已加软件拦截，写 root 脚本时同样严禁触碰）。
2. **严禁读取 QFPROM 安全行 (`0x0005c000+0x00..0xBF`) 或全量扫描 `/sys/kernel/debug/regmap/0-00/registers`**：`0x0005c000` 前 `0xC0` 字节受高通 TrustZone XPU 硬件防火墙保护（越界读取即触发 XPU 安全复位），仅 `0xD0..0xD7` 与 `0xEF` 温度校准字节属于非安全世界可读（`system_ctl.py` 已封装好安全只读接口）。
3. **严禁在 `wcn36xx` 运行时执行 `iw dev wlan0 set type __ap`**：切换 AP/STA 必须走 `/usr/local/sbin/ufi-net-apply.sh` 或 Web API。
4. **严禁将 `/var/lib/ufi-manager/ufi.db`、AI API Key、B 站/贴吧 Cookie、机场订阅链接、GitHub PAT Token、Secret Gist ID、用户邮箱授权码或 WiFi 密码提交进 Git 仓库**（此类敏感数据仅允许保存在棒子本地数据库）。
5. **基带端口掉线处理**：若遇到极端基站信令导致 `/dev/wwan0qmi0` 消失，直接执行 `/usr/local/sbin/ufi-modem-recover.sh`（或调用 `POST /api/cellular/reset {"hard":true}`），可在不重启系统的情况下热重载 `4080000.remoteproc` 恢复基带（后台看门狗亦会在 20 秒内自动执行）。

---

## 5. 前端改动、脱敏示例截图与双语发版同步规范（接手 Agent 必读）

1. **中性措辞与语言策略**：
   - 设备端 Web 界面 (`ufi-manager/static/*`) **仅维护中文版**（避免多语言包浪费 4 GB eMMC），但所有新增 UI 文本和公开文档一律保持**中性工程措辞**（不得写入个人运营商名称、地点或私有中转域名）。
   - 公开文档始终维护**中英双语**（中文根文档 + `README.md` / `docs/en/*.md`），英文文档直接复用同一套中文示例截图。
2. **修改前端或新增接口时同步 `scripts/gen_docs_screenshots.py`**：
   - 截图脚本在电脑本地通过 Mock Server 渲染，**零设备负载、零真实隐私**，并内置短语 + 通用关键词正则双层脱敏（`sanitize_demo_text()`）自动过滤 `index.html` 与 `app.js`。
   - **新增 `/api/...` 接口**：在 `build_demo_payloads()` 中补充 100% 虚构示例返回，确保 README 截图呈现饱满数据而非空状态。
   - **新增一级侧边栏页面**：同步更新 `gen_docs_screenshots.py` 的横屏/竖屏截图列表以及 `README.md` / `README_zh.md` 画廊表格。
3. **测试与一键发版（仅限 `main` 分支）**：
   - 先执行 `python scripts/deploy_ufi_manager.py` 部署到 410 设备真机验证；
   - 再以**中英双语摘要**运行 `python scripts/release.py --bump patch|minor --notes "<EN summary> / <中文摘要>" --push`（自动重截脱敏图 → 双轮防泄密审计 → 同步更新中英文 `CHANGELOG.md` → 推送 `main` 与标签触发 GitHub Actions 发布 Release；未动界面时可追加 `--skip-screenshots`）。
