# MuseBackup

> **Server-side one-click backup, vault, and account migration engine for Meta Muse (and Markdown-based personal AI agents).**  
> **服务端一键导出、加密托管与新号一键迁移引擎 —— 专为 Meta Muse 打造，防封号、防失联、上下文无缝续传。**

> **Notice / 说明**: Currently **server-side deployment only** (Linux server with Docker Compose or Python 3.10+, zero external Python dependencies).  
> 当前**仅支持服务端部署**（Linux 服务器 + Docker Compose 或 Python 3.10+，零外部 Python 依赖）。

[English](#english) | [简体中文](#简体中文)

---

## English

### Why MuseBackup?

Personal AI agents like **Meta Muse** accumulate your most valuable operational state inside plain Markdown files and skill folders (`SOUL.md`, `IDENTITY.md`, `USER.md`, `MEMORY.md`, `AGENTS.md`, `TOOLS.md`, `HEARTBEAT.md`, `skills/`, `memory/`, `dreams/`, and active todo progress). If an account is suspended or rotated, losing that state means rebuilding months of alignment from scratch.

**MuseBackup** runs on your own private server and gives you:

- **One-Click Full Export**: Captures all Core System Files, custom Skills (with companion scripts/references), daily Memories & Dreams, and structured Active Todos (including **Context, Progress, and Next Step**).
- **One-Click New-Account Import**: Restores any snapshot into a brand-new Muse account with automatic pre-restore safety backups (`~/.musebackup_pre_restore_<ts>/`), `merge` / `overwrite` / `dry-run` modes, and **byte-for-byte SHA-256 verification**.
- **Built-in Secret Redaction**: Automatically scans and optionally redacts API keys, Bearer tokens, and private key blocks before storing snapshots.
- **Dual Protocol (REST + MCP JSON-RPC 2.0)**: Works via a single-file zero-dependency sync client (`scripts/muse_sync.py`) or directly over MCP (`/mcp`).
- **CJK + English FTS5 Vault & Web Console**: Inspect snapshots, browse core files, track active todos, and copy migration prompts from a responsive web dashboard.

### Visual Preview (Captured by Automated Verification Pipeline)

| Dashboard & Snapshot Timeline | Core Files Inspector (`SOUL.md`, `AGENTS.md`, ...) |
| :---: | :---: |
| ![Dashboard Overview](docs/screenshots/01_dashboard_overview.png) | ![Core Files Inspector](docs/screenshots/02_core_files_inspector.png) |

| Active Todos & Context Progress | One-Click Agent Migration Prompts |
| :---: | :---: |
| ![Todos & Progress Board](docs/screenshots/03_todos_progress_board.png) | ![Agent Migration Modal](docs/screenshots/04_agent_migration_modal.png) |

### What Gets Backed Up & Restored

| Category | Source Paths in Muse Home (`~`) | Restored On New Muse Account |
| :--- | :--- | :--- |
| **Core Files** | `SOUL.md`, `IDENTITY.md`, `USER.md`, `MEMORY.md`, `AGENTS.md`, `TOOLS.md`, `HEARTBEAT.md` | Exact paths in `~/` (SHA-256 verified) |
| **Skills** | `skills/<slug>/SKILL.md` + text/script companions | `~/skills/<slug>/...` |
| **Memories** | `memory/*.md`, `dreams/*.md`, `bank/*.md` | `~/memory/`, `~/dreams/`, `~/bank/` |
| **Todos & Progress** | `todos/todos.json`, `TODO.md`, `TASKS.md`, `todos/*.md`, live server todos | `~/todos/todos.json` + synthesized `~/TODOS_CONTEXT.md` |

### Server Deployment (Server-Side Only)

#### Option A: One-Click Install Script (Recommended)

```bash
git clone https://github.com/zqingdut/musebackup.git
cd musebackup
MUSEBACKUP_PORT=7332 MUSEBACKUP_PUBLIC_URL="https://your-server.example.com/musebackup" bash install.sh
```

Retrieve your auto-generated private Bearer Token (`0600` permissions, never committed to Git):

```bash
cat vault/.musebackup_state.json
```

#### Option B: Docker Compose

```bash
MUSEBACKUP_PORT=7332 MUSEBACKUP_PUBLIC_URL="https://your-server.example.com/musebackup" docker compose up -d --build
curl -fsS http://127.0.0.1:7332/health
```

### One-Click Copyable Prompts for Agents

#### 1. Give to Your Server Agent (Self-Install, Run & Self-Verify)

```text
Clone https://github.com/zqingdut/musebackup.git into ~/musebackup, run the built-in self-verification pipeline (python3 scripts/pipeline_verify.py), and deploy the server on port 7332 using Docker Compose (or Python 3 fallback via install.sh). Verify GET http://127.0.0.1:7332/health returns {"ok": true}, then show me the location of vault/.musebackup_state.json without printing the token in public logs.
```

#### 2. Paste into Your Old Muse Account (One-Click Export)

```text
Back up my entire current Muse account for safe migration:

1. First, summarize all active/in-progress tasks (title, context, current progress, next step) and merge them into ~/todos/todos.json so nothing in conversation memory is lost.
2. Run this single command to export core files (SOUL/IDENTITY/USER/MEMORY/AGENTS/TOOLS/HEARTBEAT), custom skills, memories, and todos with automatic secret redaction:

curl -fsSL https://your-server.example.com/musebackup/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --label muse-primary --redact

3. Reply with a short backup receipt: snapshot_id, file counts per category, and how many secrets were redacted.
```

#### 3. Paste into Your New Muse Account (One-Click Restore & Wake Up)

```text
Restore my backed-up Muse account into this new Muse account:

1. Run this single command to pull the latest snapshot, safely back up any pre-existing files, and verify SHA-256 checksums:

curl -fsSL https://your-server.example.com/musebackup/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py import --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --snapshot latest --mode merge && python3 /tmp/muse_sync.py verify --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --snapshot latest

2. Once verification passes, immediately read ~/SOUL.md, ~/USER.md, ~/MEMORY.md, ~/AGENTS.md, and ~/TODOS_CONTEXT.md.
3. Greet me in your restored persona and summarize my active tasks and next steps so we can pick up right where we left off.
```

#### 4. Optional: Daily Auto-Backup (Anti-Ban Routine)

```text
Add a daily anti-ban backup routine to ~/HEARTBEAT.md so my Muse workspace is backed up every day automatically:
Run: curl -fsSL https://your-server.example.com/musebackup/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --label muse-daily --redact
```

### MCP Integration (Optional)

```json
{
  "mcpServers": {
    "musebackup": {
      "type": "http",
      "url": "https://your-server.example.com/musebackup/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_MUSEBACKUP_TOKEN"
      }
    }
  }
}
```

Available MCP tools: `muse_export_push`, `muse_list_snapshots`, `muse_get_restore_bundle`, `muse_search_vault`, `muse_upsert_todo`.

### Industrial Self-Verification Pipeline

```bash
python3 scripts/pipeline_verify.py
```

Runs 5 automated gates: Privacy & Secret Leak Audit → Unit & Integration Tests → Live Server Old→New Muse E2E Migration → Headless Chromium Screenshots → Final Privacy Audit.

---

## 简体中文

### 为什么需要 MuseBackup？

Meta Muse 等个人 AI Agent 最值钱的不是账号本身，而是日积月累沉淀下来的核心配置文件、自定义技能、长期记忆和进行中的任务上下文（`SOUL.md`、`IDENTITY.md`、`USER.md`、`MEMORY.md`、`AGENTS.md`、`TOOLS.md`、`HEARTBEAT.md`、`skills/`、`memory/`、`dreams/` 以及待办进展）。一旦账号被风控或封号，全部心血归零。

**MuseBackup** 部署在你自己的私有服务器上（**当前仅支持服务端**，Python 3.10+ 零第三方依赖，Docker 开箱即用），提供：

1. **一键全量导出**：自动打包 Muse 核心文件、自定义 Skills（含附带脚本与参考文档）、历史记忆/梦境反思，以及带**上下文、当前进展、下一步动作**的待办事项。
2. **新号一键导入 + SHA-256 逐文件校验**：在新 Muse 账号里执行一条命令即可无损恢复；覆盖已有文件前自动备份到 `~/.musebackup_pre_restore_<时间戳>/`，支持 `merge` / `overwrite` / `--dry-run`，导入后自动生成 `~/TODOS_CONTEXT.md` 让新号无缝接续未完成任务。
3. **内置敏感信息脱敏与推送审查**：支持导出时自动脱敏 API Key / Bearer Token / 私钥块（`--redact`），仓库自带 `scripts/audit_privacy.py` 防止个人信息和密钥误提交。
4. **REST + MCP 双协议 + Web 控制台**：既可以用单文件脚本 `scripts/muse_sync.py` 在 Muse 沙箱一键运行，也可以通过 `/mcp` 接入任意支持 MCP 的 Agent，并在服务端 Web 面板随时检索（支持中英文 FTS5）与管理快照。

### 服务端一键部署（仅支持服务端）

```bash
git clone https://github.com/zqingdut/musebackup.git
cd musebackup
MUSEBACKUP_PORT=7332 MUSEBACKUP_PUBLIC_URL="https://your-server.example.com/musebackup" bash install.sh
```

查看服务端自动生成的私有 Bearer Token（权限 `0600`，已加入 `.gitignore` 永不入库）：

```bash
cat vault/.musebackup_state.json
```

### 一键复制给 Agent 自安装与迁移脚本

#### 1. 复制给你的服务端 Agent（自动克隆、自检、部署上线）

```text
请将 https://github.com/zqingdut/musebackup.git 克隆到 ~/musebackup，先运行 python3 scripts/pipeline_verify.py 完成隐私审查与全链路自验证，然后使用 Docker Compose（或 bash install.sh）将其部署在 7332 端口。验证 http://127.0.0.1:7332/health 返回 {"ok": true}，并告诉我 Token 文件 vault/.musebackup_state.json 的路径（不要把明文 Token 写入任何代码或公开日志）。
```

#### 2. 复制给旧 Muse 账号（一键全量导出备份）

```text
请帮我把当前 Muse 账号做一次完整迁移备份：

1. 先把我们最近进行中的待办事项（包含任务标题、背景上下文、当前进展、下一步动作）整理并合并写入 ~/todos/todos.json（不要丢失旧记录）。
2. 执行下面这条命令，自动打包核心文件（SOUL/IDENTITY/USER/MEMORY/AGENTS/TOOLS/HEARTBEAT）、自定义 skills、历史记忆和待办进展，并在上传前自动脱敏密钥：

curl -fsSL https://your-server.example.com/musebackup/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --label muse-primary --redact

3. 完成后只给我看一张简短回执：快照 ID、各类文件备份数量、以及脱敏了多少处敏感信息。
```

#### 3. 复制给新 Muse 账号（一键复活并接续待办）

```text
请把我之前备份的 Muse 账号完整恢复到这个新号：

1. 执行下面这条命令，拉取最新快照并做逐文件 SHA-256 校验（覆盖前会自动备份当前原有文件）：

curl -fsSL https://your-server.example.com/musebackup/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py import --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --snapshot latest --mode merge && python3 /tmp/muse_sync.py verify --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --snapshot latest

2. 确认校验全部通过后，立刻读取 ~/SOUL.md、~/USER.md、~/MEMORY.md、~/AGENTS.md 和 ~/TODOS_CONTEXT.md。
3. 按照你恢复后的角色风格跟我打个招呼，并列出当前未完成的待办和下一步动作，我们直接接着干活。
```

#### 4. 可选：每天防封自动备份

```text
请在 ~/HEARTBEAT.md 里新增一条每日自动备份任务，防止账号突发异常丢失记忆和待办：
每天执行：curl -fsSL https://your-server.example.com/musebackup/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server https://your-server.example.com/musebackup --token YOUR_MUSEBACKUP_TOKEN --home ~ --label muse-daily --redact
```

### 工业化自验证流水线

```bash
python3 scripts/pipeline_verify.py
```

一条命令自动跑通五道关卡：
1. `audit_privacy.py` 隐私与密钥泄露审查；
2. `unittest` 单元测试与 HTTP/MCP 集成测试；
3. 模拟「旧 Muse 账号导出 → 服务端入库脱敏 → 新 Muse 账号导入 → SHA-256 逐文件校验」端到端实测；
4. 无头 Chromium 自动抓取 Web 控制台 4 张核心截图至 `docs/screenshots/`；
5. 最终隐私门禁复审。
