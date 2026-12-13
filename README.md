# GitHub Copilot 额度监控

一个基于 Streamlit 的 GitHub Copilot 额度和 AI Credits 使用情况监控面板，支持：

- 查看当前 Copilot 订阅计划、账户类型、剩余额度和重置时间（免费版暂时不兼容）
- 按模型查看 AI Credits 使用量
- 保存每日额度与模型用量历史
- 查看本月趋势图和模型明细
- 网络请求失败时使用本地历史数据离线展示
- 第一次使用提供回填本月缺失的历史日期功能

## 在线示例

可以直接访问在线示例体验：

[Copilot 额度监控 · Streamlit](https://app-copilot-monitor-adymgqt4yvi8wh6gvawcc5.streamlit.app/)

在线示例部署在 Streamlit Cloud。登录时，Personal Access Token 会通过 HTTPS 发送给部署服务器，由服务器在会话中使用并转发给 GitHub。仅在信任部署方时输入短期、最小权限的 Token。需要自行控制凭据时，请本地运行。

## 项目结构

```text
.
├── backend/
│   ├── app.py              # Streamlit 入口、登录门禁和页面编排
│   ├── api_server/         # FastAPI 只读数据服务
│   ├── dashboard.py        # 页面布局、图表和交互
│   ├── data_service.py     # 数据获取、缓存和离线降级
│   ├── api_client.py       # GitHub API 客户端
│   ├── core_logic.py       # 配额解析和用量聚合
│   ├── database.py         # Supabase 数据访问
│   ├── authenticate.py     # GitHub 凭证验证
│   └── logger_setup.py     # 全局日志配置
├── requirements.txt       # Streamlit 依赖
└── requirements-api.txt   # FastAPI 独立依赖
```

## 运行环境

- Python 3.11 或更高版本
- GitHub 账户及 Copilot 使用权限
- Supabase 项目，用于持久化历史数据

## 安装依赖

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

如果 PowerShell 禁止执行虚拟环境脚本，也可以直接使用：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 方案 B · FastAPI + PWA 本地运行

方案 B 使用同源部署：FastAPI 同时提供 API 和 `frontend/` 静态文件。浏览器通过服务端 Session Cookie 登录；GitHub Token 和 Supabase Service Role Key 始终只保存在服务端环境变量中。原有 Streamlit 和 Android APK 保持独立，不需要修改其登录流程。

### 1. 安装 API 依赖并准备配置

从项目根目录执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-api.txt
if (!(Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.api.example' -Destination '.env' }
```

使用交互脚本生成应用密码哈希（脚本不会把明文密码写入文件）：

```powershell
.\.venv\Scripts\python.exe scripts\create_password_hash.py
```

把输出的 `COPILOT_MONITOR_PASSWORD_HASH` 写入本地 `.env`。另外生成 Session 签名密钥：

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

将输出填入 `SESSION_SIGNING_SECRET`。再配置 `COPILOT_GITHUB_USERNAME`、`COPILOT_GITHUB_TOKEN`、`SUPABASE_URL` 和 `SUPABASE_SERVICE_ROLE_KEY`。这些值不能提交到 Git，也不能放进前端文件。

本地 HTTP 开发设置：

```dotenv
SESSION_COOKIE_SECURE=false
SESSION_DB_PATH=backend/sessions.sqlite3
SESSION_TTL_SECONDS=604800
```

仅本地 HTTP 测试使用 `SESSION_COOKIE_SECURE=false`。生产 HTTPS 必须设置为 `true`。Session SQLite 文件应加入忽略规则，不要提交。

### 2. 启动服务

```powershell
.\.venv\Scripts\python.exe -m uvicorn api_server.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

打开：

- PWA：<http://127.0.0.1:8000/>
- 登录状态：<http://127.0.0.1:8000/api/auth/me>
- Swagger：<http://127.0.0.1:8000/docs>

PWA 登录时输入刚才设置的应用密码。浏览器使用 HttpOnly Session Cookie；CSRF Token 通过独立接口取得，并在登录、退出等写请求中放入 `X-CSRF-Token` 请求头。前端不保存 GitHub Token、Session ID 或长期 API Key。

### 3. API 接口

| 接口 | 认证 | 用途 |
| --- | --- | --- |
| `GET /api/health` | 无 | 健康检查 |
| `GET /api/auth/csrf` | 无 | 初始化 CSRF Cookie 并取得请求 Token |
| `POST /api/auth/login` | CSRF | 密码登录并创建 Session |
| `GET /api/auth/me` | 无（只返回状态） | 检查当前 Session |
| `POST /api/auth/logout` | Session + CSRF | 注销 Session |
| `GET /api/usage` | Session | 当前额度及模型消耗 |
| `GET /api/history?year=2026&month=12` | Session | 每日历史记录 |

`quota` 是套餐配额，`billed_credits` 是 GitHub 账单 Gross Credits，两者口径独立。API 查询不会自动写入历史；目前历史快照仍由原有 Streamlit 刷新与回填流程维护。

### 4. 回归测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_api_server.py -v
```

测试覆盖健康检查、Session 登录/退出、HttpOnly Cookie、CSRF 校验、错误密码与限流、私有接口访问控制、额度数据和历史查询。

### 5. 云端部署注意事项

- 使用 HTTPS，并设置 `SESSION_COOKIE_SECURE=true`。
- `SESSION_SIGNING_SECRET` 和密码哈希通过平台 Secrets 配置。
- SQLite Session 数据库必须放在持久化磁盘上；若使用多实例或无持久化文件系统，应改用共享 Session 存储（例如 Redis/Postgres），不能依赖实例本地 SQLite。
- 反向代理必须正确传递 Host 和 HTTPS 信息；部署后验证 Cookie 的 Secure 属性。
- PWA Service Worker 只缓存静态资源，绝不缓存 `/api/` 响应。

## 创建 GitHub Personal Access Token

本项目登录时需要 GitHub 用户名和 Personal Access Token。Token 只保存在当前 Streamlit 会话中，不应提交到代码仓库或写入日志。

### 1. 打开 Token 设置

登录 GitHub 后打开：

<https://github.com/settings/personal-access-tokens>

也可以通过以下菜单进入：

`Settings` → `Developer settings` → `Personal access tokens` → `Fine-grained tokens`

### 2. 创建 Token

点击 **Generate new token**。如果 GitHub 要求验证身份，请按页面提示完成验证。

### 3. 填写基本信息

可参考：

- **Token name**：`Copilot-Quota-Monitor`
- **Description**：`Read Copilot billing usage for personal dashboard`
- **Expiration**：设置合理的有效期，过期后需要重新生成
- **Resource owner**：选择拥有 Copilot 订阅和账单数据的个人账户

### 4. 设置 Repository access

本项目读取的是个人账户的 Copilot 额度和账单使用数据，不需要为了该功能开放仓库内容权限。不要授予与项目无关的仓库访问权限。

### 5. 设置 Account permissions

在 **Account permissions** 中，根据 GitHub 当前 Billing REST API 的权限要求，为 **Plan** 选择 **Read-only**。

注意：

- **Plan** 是账户级权限，不是仓库权限。
- 不要把 Plan 与 `Contents`、`Issues` 等仓库权限混淆。
- 如果当前 Token 类型或账户页面没有 Plan 权限，不要随意授予其他高权限；请先查看 GitHub 官方 Billing REST API 的最新要求。
- 始终遵循最小权限原则。

### 6. 生成并保存 Token

点击 **Generate token**。GitHub 通常只在生成时显示完整 Token，请立即复制并安全保存。离开页面后通常无法再次查看原始值。

## 配置 Supabase

应用使用 Supabase 保存每日历史数据。创建 Supabase 项目后，在项目的 SQL Editor 中创建以下两张表：

创建 Supabase 时请注意：

- 选择与使用者所在区域和部署环境相适合的项目区域；项目创建后通常不能直接更换区域。
- 保存好项目 URL 和密钥。项目 URL 可以用于连接配置，但密钥必须保密。
- 生产环境建议使用服务端密钥，并只通过 Streamlit Secrets 配置；不要把密钥写入 Python 文件、README、截图或提交记录。
- `SUPABASE_SERVICE_ROLE_KEY` 具有较高权限，会绕过行级安全（RLS）。必须避免泄露，不能放在前端代码、浏览器脚本或公开仓库中。
- 使用下方建表和授权方式时，后端需要服务端密钥。前端和公开客户端无权直接读写历史表。
- 下面的表使用 `(record_date, username)` 和 `(record_date, username, model_name)` 作为联合主键，不能省略，否则 `upsert` 无法按预期去重。
- `record_date` 应使用 `date` 类型，额度字段应使用 `double precision` 或其他能够保存小数的数值类型。
- 执行 SQL 后，请确认两张表已成功创建，并检查表名、列名和联合主键与下面定义完全一致。

```sql
create table if not exists total_daily_usage (
  record_date date not null,
  username text not null,
  included_credits double precision not null default 0,
  used_credits double precision not null default 0,
  remaining_credits double precision not null default 0,
  primary key (record_date, username)
);

create table if not exists model_daily_usage (
  record_date date not null,
  username text not null,
  model_name text not null,
  used_credits double precision not null default 0,
  primary key (record_date, username, model_name)
);

alter table public.total_daily_usage enable row level security;
alter table public.model_daily_usage enable row level security;
revoke all privileges on table public.total_daily_usage, public.model_daily_usage
  from public, anon, authenticated;
grant select, insert, update, delete
  on table public.total_daily_usage, public.model_daily_usage to service_role;
```

已有部署也要执行上面的 `alter table`、`revoke` 和 `grant`。在测试环境确认服务端仍可读写历史，且匿名和普通认证角色都无法直接访问两张表。现有项目如有其他消费者，请先核对访问依赖。见 [Supabase 行级安全文档](https://supabase.com/docs/guides/database/postgres/row-level-security)。

在项目根目录创建 `.streamlit/secrets.toml`。该文件已被 `.gitignore` 忽略，不要提交到 Git：

```toml
SUPABASE_URL = "https://your-project.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "your-supabase-service-role-key"
```

配置项名称可兼容 `SUPABASE_KEY` 或 `[supabase]`，但值仍应为服务端密钥。

### 应用数据库迁移

建表后，在 Supabase SQL Editor 执行 [migrations/001_atomic_usage.sql](migrations/001_atomic_usage.sql)，再启动新版应用。已有部署先备份，在测试库确认只有服务端角色能执行保存函数，并确认保存失败时总记录和模型明细都会回滚。

如果旧库的 `record_date` 是文本，接着执行 [migrations/002_normalize_record_date.sql](migrations/002_normalize_record_date.sql)。已执行 001 的部署可直接执行 002。002 会保留历史记录，并将两张表的日期列统一为 `date`。若旧值无法转换或转换后产生重复键，事务会回滚。

新版趋势只使用账单 Gross Credits。旧记录和配额快照保留，旧口径账单记录可用回填补齐。应用只回填本月；其他月份旧记录不会自动重算。

## 启动应用

在项目根目录运行：

```powershell
.\.venv\Scripts\streamlit.exe run backend\app.py
```

或在已激活虚拟环境后运行：

```powershell
streamlit run backend\app.py
```

浏览器打开 Streamlit 输出的本地地址，输入 GitHub 用户名和 Token 登录。

## 使用说明

### 刷新数据

点击 **刷新数据** 会绕过 15 分钟 API 缓存，重新获取 GitHub 数据，并保存当天快照。

### 回填本月历史数据

点击 **回填本月历史数据** 后，应用从本月第一天读取到昨天的账单，逐日累计 Gross Credits。只有取齐数据才提交数据库事务。事务只补齐缺失日期和旧口径日期，保留已迁移快照和历史配额。

## 缓存、离线模式和日志

- 用量缓存只在当前会话保存已解析数据，保留原采集时间，15 分钟或日期变化时失效。手动刷新绕过缓存。旧 JSON 缓存不再读取或更新。
- GitHub 请求失败时，如果能从 Supabase 读取历史快照，页面会显示历史数据。该模式仍需要连接部署服务器和 Supabase。
- 日志写入 `backend/app.log`，同时输出到控制台。
- 日志初始化是幂等的，Streamlit 重载不会重复添加日志处理器。
- Token 不应出现在日志、截图、提交记录或公开 issue 中。

## 常见问题

### 提示缺少 Supabase 配置

确认 `.streamlit/secrets.toml` 存在，并至少配置：

```toml
SUPABASE_URL = "..."
SUPABASE_SERVICE_ROLE_KEY = "..."
```

### Token 验证失败

检查用户名是否与 Token 所属账户一致、Token 是否过期，以及账户级 **Plan: Read-only** 权限是否已授予。必要时撤销旧 Token 后按本文步骤重新生成。

### 页面没有当天历史数据

成功获取账单后保存当天快照。配额接口暂不可用时仍可看账单。如果当天没有打开应用，之后点击 **回填本月历史数据** 即可补齐缺失日期。

## 安全提醒

- 不要提交 `.streamlit/secrets.toml`、`.env`、Token、Supabase 密钥或 `backend/app.log`。
- 不要在 issue、截图或聊天记录中粘贴完整 Token。
- Token 泄露后应立即在 GitHub 设置中撤销并重新生成。
- 仅授予项目实际需要的最低权限。


## PWA Session ??????????

??????? B ?????? `COPILOT_MONITOR_API_KEY` / Swagger Bearer Authorize ?????????? PWA??? PWA ??????????????? Session Cookie?GitHub Token ? Supabase Service Role Key ??????????????

### ????

???????? `.env.api.example` ? `.env`????

- `COPILOT_GITHUB_USERNAME`
- `COPILOT_GITHUB_TOKEN`
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- `SESSION_SIGNING_SECRET`??? 32 ?????
- `COPILOT_MONITOR_PASSWORD_HASH`?????? PBKDF2 ??
- `SESSION_COOKIE_SECURE=false`????? HTTP ???HTTPS ?????? true
- `SESSION_DB_PATH`?SQLite Session ???????????????

?? Session ?????

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

?????????????????????????????????

```powershell
.\.venv\Scripts\python.exe -c "import getpass, sys; sys.path.insert(0, 'backend'); from api_server.security import hash_password; print(hash_password(getpass.getpass('New app password (12+ chars): ')))"
```

???????? `.env` ? `COPILOT_MONITOR_PASSWORD_HASH`??????? 12 ??????? `.env`??????????? Session ?????? Git?

### ?? PWA

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-api.txt
.\.venv\Scripts\python.exe -m uvicorn api_server.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

????? <http://127.0.0.1:8000/>????????????????? HttpOnly Session Cookie?CSRF ?????? CSRF Token ? `X-CSRF-Token` ????PWA ??? GitHub Token?????? Session Cookie ?? localStorage/sessionStorage?

### ????

- `GET /api/auth/csrf`??? CSRF Token ??? CSRF Cookie?
- `POST /api/auth/login`???????? CSRF ????
- `GET /api/auth/me`????????
- `POST /api/auth/logout`????? Session??? CSRF ????
- `GET /api/usage`?`GET /api/history`??????? Session?

Session ID ??? SQLite ??Cookie ?? HttpOnly?SameSite=Lax??? `SESSION_COOKIE_SECURE` ?? Secure?????????????????????????????????????????????????? Session ???

### PWA ???????

- ??? FastAPI ?????`/`?`/assets/*`?`/manifest.webmanifest`?`/service-worker.js`?
- Service Worker ???????????? `/api/*` ?????????????????
- ?? HTTP ??????Android ????? PWA ???? HTTPS?localhost ??????????
- ????????????????? SQLite Session ????????????????????????????? Session ???
- ?????? `SESSION_COOKIE_SECURE=true`??? HTTPS??? Host??????????????
- ??????????????????? SaaS??????????

### ??

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```


### PWA 手动刷新数据

PWA 仪表盘的刷新按钮调用 `POST /api/refresh`，而不是只重新读取 `GET /api/usage`。该接口要求有效 Session 和 CSRF Token，执行以下流程：

1. 实时调用 GitHub Copilot 配额和 AI Credits 账单接口，不使用 Streamlit 的 15 分钟会话缓存。
2. 聚合各模型 Gross Credits。
3. 通过现有 Supabase RPC `save_copilot_usage` 保存当天额度、总账单和模型快照。
4. 返回本次采集的最新额度和模型明细；前端随后重新读取历史记录，确保图表包含刚保存的快照。

并发刷新时，同一 FastAPI 进程只允许一个刷新任务；重复请求返回 HTTP 409。GitHub 采集失败返回 502；数据采集成功但历史保存失败返回 503，不会显示“刷新成功”。多进程/多实例部署时，当前进程内锁不能跨实例互斥，需改用 Redis 等共享锁。


### 自动定时刷新与桌面快捷启动（Windows）

FastAPI 启动后会在后台自动采集 Copilot 用量并保存当天快照，不需要保持浏览器页面打开。默认首次等待 60 秒，之后每 60 分钟刷新一次。可在 .env 中调整 AUTO_REFRESH_ENABLED、AUTO_REFRESH_INTERVAL_MINUTES 和 AUTO_REFRESH_STARTUP_DELAY_SECONDS。

建议保持单个 Uvicorn worker，避免多个进程重复执行定时任务。自动刷新会更新当天的每日快照，不会把每次小时级采集都另存为独立历史记录。GitHub 或 Supabase 暂时不可用时会记录错误日志，并在下一个周期重试。

双击桌面的 Copilot Monitor 快捷方式，或运行 `scripts/open_copilot_monitor.vbs`。脚本会启动托盘，检查 FastAPI 服务，并在服务就绪后打开 Edge 应用窗口。关闭窗口后，托盘和 FastAPI 继续在后台运行。

右键托盘图标可查看服务状态、打开应用、停止本机服务或退出托盘。「登录 Windows 时启动」可以开启或关闭当前用户的自启。自启只启动托盘和本机服务。

仪表盘「概览」显示刷新结果、上次尝试、最近成功和下次自动刷新时间。已登录的前端通过 `GET /api/refresh/status` 读取当前进程的状态；重启 FastAPI 后，这些状态从头记录。

日志位于 `logs/fastapi.stdout.log` 和 `logs/fastapi.stderr.log`。也可以运行 `scripts/stop_copilot_monitor.ps1` 停止托盘启动的服务。
