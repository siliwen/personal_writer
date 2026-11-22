# 墨小小 (moxx.cn) ECS 部署手册

适用：阿里云 ECS，Alibaba Cloud Linux 3（CentOS 系），已购并开机，moxx.cn 已解析到 ECS 公网 IP。

## 准备好的东西
1. 代码 git 仓库地址（GitHub / 阿里云 Code / Gitee 均可，私有仓库用带 token 的 URL）
2. 通义千问 API Key（DashScope），或 OpenAI 兼容 key
3. Let's Encrypt 用的邮箱（任意有效邮箱）

## 0. 生成本地部署包（moxx-deploy.tar.gz）

在本地项目根目录执行：

```bash
bash scripts/make-deploy-package.sh
```

脚本**仅打包运行所需**：`apps/`、`package.json`、`package-lock.json`、`scripts/`、`.env.example`、`README.md`；
自动排除一切过程文件（`00~09_` 文档文件夹、测评集、eval_sets、references、design-preview、outputs、tools）、
依赖（`node_modules`/`.venv`/`.next`）、密钥（`.env.local`）与数据库（`*.db`）。
生成 `moxx-deploy.tar.gz` 后，按下方「方式一」上传即可。

> ⚠️ 不要用 `git archive` 或裸 `tar` 直接打包根目录，否则会把 PRD/需求/产品设计等过程文件和非运行依赖一起带进生产包。

## 步骤

> 两种代码来源（二选一）：
> - **方式一（推荐，最简单）**：用 `moxx-deploy.tar.gz` 上传包，不依赖 GitHub；
> - **方式二**：`export GIT_REPO=...` 让脚本自动 clone（需 GitHub 可访问）。
> 下面以**方式一**为主。

### A. 上传文件到 ECS
在 Workbench 文件管理器里，把以下文件上传到 ECS（如 `/root/`）：
- `moxx-deploy.tar.gz` （代码包，已排除 node_modules/.venv/.next/*.db/.env.local）
- `ec2-deploy.sh` （一键部署脚本）
- （`env.local.example` 仅供参考，脚本会自动生成真实配置）

> 也可用 scp 从本地推：
> `scp moxx-deploy.tar.gz ec2-deploy.sh root@<ECS公网IP>:/root/`

### B. 在 ECS 上解压代码 + 执行部署
```bash
# 1) 解压代码到 /opt/moxx（脚本会从这个目录构建）
sudo mkdir -p /opt/moxx
sudo tar -xzf /root/moxx-deploy.tar.gz -C /opt/moxx

# 2) 给脚本加执行权限
chmod +x /root/ec2-deploy.sh

# 3) 设置环境变量（key 直接在这里填，不进聊天记录）
export DASHSCOPE_API_KEY="sk-你的通义key"
export DEPLOY_DOMAIN="moxx.cn"
export CERTBOT_EMAIL="you@example.com"
# 注意：方式一不要设置 GIT_REPO，脚本会检测到代码已存在而跳过 clone

# 4) 运行（约 3–8 分钟，取决于机器性能）
sudo bash /root/ec2-deploy.sh
```
脚本会自动完成：装依赖 → 建虚拟环境装包 → 构建前端 → 注册 systemd 服务 → 配 Nginx + HTTPS → 开防火墙。

### C. 验证
- 浏览器打开 `https://moxx.cn`，应看到纸墨主题首页
- 部署脚本在首次启动时会**自动创建默认超管账号**（用户名/密码见脚本末尾输出），直接用该账号登录后台即可
- 如需更换超管账号，重跑前在环境变量设 `ADMIN_USERNAME` / `ADMIN_PASSWORD`；已有超管不会被覆盖
- 旧方式（手动提权）仍可用，仅当未配置 ADMIN_* 时备用：
  ```bash
  cd /opt/moxx/apps/api
  .venv/bin/python scripts/make_admin.py <你的用户名>
  ```

## 日常运维
| 操作 | 命令 |
|---|---|
| 看后端日志 | `journalctl -u moxx-api -n 100 -f` |
| 看前端日志 | `journalctl -u moxx-web -n 100 -f` |
| 重启服务 | `sudo systemctl restart moxx-api moxx-web` |
| 更新代码 | 见下方「更新迭代（非首次部署）」小节，按 `/opt/moxx` 是否为 git 仓库选择 tar 覆盖或 git pull |
| 证书续期（自动） | certbot 已加入 cron，一般无需手动；手动：`sudo certbot renew` |

## 更新迭代（非首次部署，已有生产环境）

生产环境已通过 tar 包解压在 `/opt/moxx`（**非 git clone，目录内无 `.git`**）。更新只需替换代码 + 重建 + 重启，**不要重跑整个 `ec2-deploy.sh`**（证书/Nginx/systemd 已就绪，重跑属多余）。

> ⚠️ **数据库位置与保护**：`ec2-deploy.sh` 把 `DATABASE_URL` 写死为 `/opt/moxx/apps/api/personal_writing_agent_mvp1.db`（**在 `apps/api/` 内**）。**更新千万不要 `rm -rf /opt/moxx/apps`**，否则会删除生产数据库！正确做法是直接用 `tar -xzf` 覆盖解压——tar 只覆盖包内文件，不会删除包外的 `*.db` / `.env.local` / `.venv` / `.next`。

### 方式 0：Codex 托管发布（推荐）

本项目支持通过阿里云 Workbench CLI 从本机托管发布到 ECS。前置条件：

- 本机已安装 `workbench` CLI。
- `C:\Users\songw\.workbench\config.json` 已配置可访问生产 ECS 的 RAM 凭证。
- 生产 ECS 仍为 `i-bp16w2dei36gapux2ew9`，地域 `cn-hangzhou`，生产目录 `/opt/moxx`。

在本地项目根目录执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/deploy-production.ps1
```

默认流程：

1. 校验 Workbench 配置并确认目标 ECS。
2. 运行后端测试和前端类型检查。
3. 生成 `moxx-deploy.tar.gz`。
4. 上传部署包到 `/opt/moxx/incoming/`。
5. 上传并执行 `scripts/remote-update-production.sh`。
6. 远端备份数据库和环境文件、停止服务、覆盖解压、执行迁移、构建前端、重启服务并检查 `/healthz`。
7. 任一步失败时，远端脚本会尝试恢复数据库、环境文件和上一份部署包。

常用参数：

```powershell
# 跳过本地测试/类型检查，仅做打包与发布
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/deploy-production.ps1 -SkipLocalChecks

# 自动确认，适合在已明确授权后执行
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/deploy-production.ps1 -NoConfirm
```

### 方式 A：tar 覆盖（默认，适用于 tar 解压的 /opt/moxx）
```bash
# 0) 先备份数据库（安全网）
sudo cp /opt/moxx/apps/api/personal_writing_agent_mvp1.db /root/moxx-db-backup-$(date +%F).db

# 1) 上传新包（本地 moxx-deploy.tar.gz 已含最新代码，无需先推远程）
scp moxx-deploy.tar.gz root@<ECS公网IP>:/root/

# 2) 覆盖解压（只覆盖源码/配置，不动 db/.env.local/.venv/.next）
sudo tar -xzf /root/moxx-deploy.tar.gz -C /opt/moxx

# 3) 修正属主（tar 以 root 解压，应用以 APP_USER 运行；<APP_USER> 见 ec2-deploy.sh）
sudo chown -R <APP_USER>:<APP_USER> /opt/moxx/apps /opt/moxx/scripts

# 4) 后端（仅源码改动时重启即可；requirements.txt 有变更才需 pip install）
cd /opt/moxx/apps/api && .venv/bin/pip install -r requirements.txt && sudo systemctl restart moxx-api

# 5) 前端（有改动时重装 + 构建 + 重启）
cd /opt/moxx/apps/web && npm install && NEXT_PUBLIC_API_BASE_URL=/api npm run build && sudo systemctl restart moxx-web
```

### 方式 B：git pull（仅当 /opt/moxx 当初是 git clone 或已 git init）
```bash
cd /opt/moxx && git pull && cd apps/web && npm install && NEXT_PUBLIC_API_BASE_URL=/api npm run build && sudo systemctl restart moxx-web
# 后端依赖有变更时：cd /opt/moxx/apps/api && .venv/bin/pip install -r requirements.txt && sudo systemctl restart moxx-api
```

> 说明：本项目 ECS 初次部署采用方式一（tar 解压），故默认走**方式 A**。把代码推到 GitHub 远程仅用于备份/团队协作，不是 ECS 更新的前置条件。

### 临时网页更新控制台（deploy-console，一次性工具）

如果你想要「放 tar 到目录 + 点按钮就更新」的网页界面，可以用仓库里的 `deploy-console/`——它是一个**独立进程、独立端口**的临时工具，**不依赖 moxx-api / moxx-web**，所以更新脚本把这两个服务停掉重建时，控制台自身不受影响，页面始终能看进度。

> ⚠️ **特性与边界**：无鉴权、无审计（只给本人临时用）；**用完请删除 `/root/deploy-console` 目录并结束进程**（它不会被打进 `moxx-deploy.tar.gz`，不会污染生产环境）。

**部署与使用**：
```bash
# 1) 把整个 deploy-console/ 传到 ECS（它不在部署包内，需单独传）
scp -r deploy-console root@<ECS公网IP>:/root/

# 2) 在 ECS 上后台启动控制台（MOXX_ROOT 指生产根目录，PORT 自定义）
cd /root/deploy-console
MOXX_ROOT=/opt/moxx PORT=9000 python3 server.py >/dev/null 2>&1 &

# 3) 安全组临时开放 9000 端口，浏览器打开 http://<ECS公网IP>:9000
# 4) 把新 moxx-deploy.tar.gz 放到 ECS 的 /opt/moxx/incoming/（scp 即可）
# 5) 页面点「检查更新包」→ 看到版本差 → 点「执行更新」，日志实时滚动
# 6) 更新完成后：kill 掉控制台进程、删除 /root/deploy-console、关闭 9000 端口
```

**它做了什么**：`执行更新` 会后台跑 `update-from-tar.sh`，顺序为
备份数据库+`.env.local` → 停 moxx-api/moxx-web → 覆盖解压（保留 `*.db`/`.env.local`/`.venv`/`.next`）→ 执行版本化数据库迁移（保数据）→ 装依赖+构建前端 → 重启+健康检查；**任一步失败自动回滚**（恢复 db 备份 + 重解压上一份代码包）。

**版本与迁移判断**：tar 内含 `deploy-manifest.json`（构建 commit / 时间 / `requires_db_migration`），控制台据此显示「当前 → 待更新」版本差并提示是否需要迁移。未来的表结构变更请在 `apps/api/app/migrations/` 下新增 `NNNN_描述.py`（导出 `upgrade(conn)`，铁律只增不改；改列用 `rebuild_table` 全量拷行），`run_migrations` 会自动按序补齐且幂等。

## 常见问题
- **首页能开但写文章 500**：多半是 `DASHSCOPE_API_KEY` 没生效或模型名不对，查 `journalctl -u moxx-api`。
- **端口被旧进程占**：`sudo lsof -i:8010` / `:3000` 找 PID 杀掉再 restart。
- **证书申请失败**：确认域名 A 记录已生效、80 端口对外可访问（安全组放行 80/443/22）。
- **私有仓库 clone 失败**：把 `GIT_REPO` 换成 `https://<user>:<token>@github.com/...` 或预先配好 SSH key。

---

## 日常小改动：一条命令、两次云调用

### 为什么会撞上 `Forbidden.SessionLimit`

`workbench` 的 `upload` / `exec` / `download` **每一次调用都会在云端开一个会话**。
会话有并发上限，而且释放很慢——实测十几分钟后才恢复。症状是：

```
StatusCode: 403  Code: Forbidden.SessionLimit
```

而 `workbench list` 不受影响（它不走会话），所以看到 `list` 正常、其余全 403，
基本就是会话被占满了，不是账号或权限问题。

**一次失败的重部署最容易踩这个坑**：逐个文件上传（10 个文件 = 10 个会话）＋
反复 `exec` 核对（每次都是新会话）＝ 十几分钟内就把额度耗光。

### 正确做法

```bash
bash scripts/deploy-site.sh                  # 只发站点
bash scripts/deploy-site.sh --api            # 站点 + 后端 app/*.py
bash scripts/deploy-site.sh --api --nginx    # 再加 nginx 配置
bash scripts/deploy-site.sh --dry-run        # 只打包，不上传
```

它把「所有要变的文件 + 一个执行脚本」打进同一个包，**只上传一次、只执行一次**：

| 步骤 | 云调用 |
|---|---|
| 本地打包 / 归一化换行 / 计算校验 | 0 |
| `workbench upload` 一个 tgz | 1 |
| `workbench exec` 解包 + 落盘 + 校验配置 + 重启 + 自检 | 1 |

`remote.sh` 里的顺序保证安全：nginx 先备份、`nginx -t` 不过就自动回滚；
后端只在 `--api` 时才重启；最后跑一遍四个公网地址的状态码。

### 三条纪律

1. **不要逐个文件 upload**。要传的文件先打包，一个包一次传。
2. **不要用 `exec` 做反复探测**。要看的指标合进同一条命令（`namei`、`tail`、
   `curl` 都能塞进一个 `exec`）。`workbench list` 随便调，它不开会话。
3. **十几分钟内不做第二次部署**。每次部署 2 个会话、约 15 分钟才释放，
   连续部署三四次就会累积到上限。改完一起发，不要改一处发一次。

### 更彻底：改成 SSH，云调用降到 0

上面只是"少用"，本质仍受会话配额约束。当前机器 **22 端口是通的**，
配好公钥后 `ssh` / `rsync` 直连，**完全不经过阿里云 API，没有会话上限**：

```bash
# 一次性：把本机公钥加进服务器
ssh-keygen -t ed25519 -C "moxx-deploy" -f ~/.ssh/moxx_deploy -N ""
# 把 ~/.ssh/moxx_deploy.pub 的内容追加到服务器的 /root/.ssh/authorized_keys

# 之后部署只有一次 rsync：
rsync -az --delete site/homepage/ root@121.40.90.16:/var/www/home/
# 需要重启后端时再补一句：
ssh root@121.40.90.16 'systemctl restart moxx-api && systemctl is-active moxx-api'
```

代价是要在服务器上多一份授权公钥（建议加 `from=` / `command=` 限制，或用一个
只能 rsync 到 `/var/www/home` 的专用账号）。是否切换取决于你对这条通道的信任程度。
