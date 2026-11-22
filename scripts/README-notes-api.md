# 「随记」内容接口

首页 `moxx.cn` 上的「随记」列表由接口提供，**更新内容不需要重新部署前端**。

## 一、设计取舍

| 决定 | 理由 |
|---|---|
| 复用 `moxx-api`（FastAPI :8010），不新起服务 | 少一个 systemd 单元、少一个 venv、少一份端口与反代；写作业务已经在这个进程里跑着 |
| 独立 SQLite 文件，不进写作主库 | 主库是 PostgreSQL + Alembic，为了三行日志做一次迁移不划算 |
| 只暴露 `/notes` 一组路径 | nginx 在 moxx.cn 下只反代 `/api/notes`，写作业务的其他接口不会出现在首页域名上 |
| 首页同源调用 | `https://moxx.cn/api/notes`，不需要 CORS |
| 读公开、写要密钥 | 列表要能被任何人看到；写入必须带 `X-API-Key` |
| **没配密钥就拒绝写入（503）** | 防止"忘了配"变成"公网可写" |

存储位置：`apps/api/data/notes.db`（首次写入时自动建表）。
密钥：环境变量 `NOTES_API_KEY`，或文件 `apps/api/data/.api-key`。

## 二、接口

| 方法 | 路径（线上） | 鉴权 | 说明 |
|---|---|---|---|
| GET | `/api/notes?limit=30` | 无 | 列表：`{items:[{id,title,date,has_body,updated_at}]}`，按日期倒序。**不含全文** |
| GET | `/api/notes/{id}` | 无 | 单条详情（含 `body`），详情页用；不存在返回 404 |
| POST | `/api/notes` | `X-API-Key` | 新建，201 返回该条 |
| PATCH | `/api/notes/{id}` | `X-API-Key` | 改 title / body / date 任意字段 |
| DELETE | `/api/notes/{id}` | `X-API-Key` | 删除，204 |
| POST | `/api/notes/media` | `X-API-Key` | 上传配图（multipart，字段名 `file`），201 返回 `{url:"/media/xxx.jpg"}` |

入参约束：`title` 1–120 字；`body` ≤20000 字（可为空，为空时首页只显示标题、不可点）；
`date` 支持 `2026-11-22` / `2026.11.22` / `2026/11/22` / `2026.11`（只给年月取 1 号），缺省为今天。
错误码统一：入参问题 400；未配置密钥 503；密钥错 401；不存在 404；图片超限 413。

## 三、正文格式（极简，不需要富文本编辑器）

| 写法 | 渲染 |
|---|---|
| 空行分隔 | 段落 |
| `## 小标题` | 二级标题 |
| `> 引用` | 带竖线的引用块 |
| `**加粗**` | 行内加粗（只认成对星号，落单的按普通字符显示） |
| 独占一行的 `![说明](/media/x.png)` | 通栏配图，说明作图片下方小字 |

图片必须先通过 `POST /api/notes/media` 上传拿到 `/media/...` 的 URL，再写进正文。
上传只收 PNG / JPEG / WebP / GIF，**类型按文件头魔数判定，不看扩展名和 Content-Type**；
明确不接受 SVG（能带脚本，直出等于开 XSS 口子）。单张上限 8MB。

## 四、页面与路由

| 网址 | 文件 |
|---|---|
| `moxx.cn/` | `/var/www/home/index.html` |
| `moxx.cn/notes/{id}` | `/var/www/home/notes/index.html`（nginx `try_files` 回落，真网址、零构建） |
| `moxx.cn/media/xxx.png` | `/opt/moxx/apps/api/data/media/xxx.png`（nginx alias 直出） |


## 五、服务器一次性配置

```bash
# 1) 写入密钥（内容与本地 .secrets/notes-api-key 完全一致）
APP_DIR=/opt/moxx   # 换成实际的 DEPLOY_DIR
APP_USER=$(stat -c %U "$APP_DIR/apps/api/.venv")

sudo mkdir -p "$APP_DIR/apps/api/data/media"
sudo sh -c 'printf "%s\n" "把本地 .secrets/notes-api-key 的内容粘这里" > '"$APP_DIR"'/apps/api/data/.api-key'
sudo chmod 600 "$APP_DIR/apps/api/data/.api-key"
sudo chown -R "$APP_USER:$APP_USER" "$APP_DIR/apps/api/data"
# 后端要写 media/，nginx（www-data）要读 media/：755 目录 + 644 文件
sudo chmod 755 "$APP_DIR/apps/api/data" "$APP_DIR/apps/api/data/media"

# 2) 更新 nginx（moxx.cn 的 server 块新增 /api/notes 反代、/notes/ 回落、/media/ 直出）
sudo cp site/homepage/moxx.conf /etc/nginx/sites-available/moxx.conf
sudo nginx -t && sudo systemctl reload nginx

# 3) 重启后端，让 /notes 路由生效
sudo systemctl restart moxx-api
sudo systemctl status moxx-api --no-pager

# 4) 自检
curl -s https://moxx.cn/api/notes                      # 应返回 {"items":[...]}
curl -sI https://moxx.cn/notes/1 | head -1             # 应 200（内容是"这篇不存在"由页面自己显示）
```

> `moxx.conf` 里 `/media/` 的 `alias` 路径必须等于实际的 `DEPLOY_DIR`（默认 `/opt/moxx`），
> 不一致的话图片会是 404。

## 六、上线时要传的文件

| 本地 | 服务器 |
|---|---|
| `apps/api/app/notes_store.py` | `${APP_DIR}/apps/api/app/notes_store.py` |
| `apps/api/app/notes_routes.py` | `${APP_DIR}/apps/api/app/notes_routes.py` |
| `apps/api/app/main.py` | `${APP_DIR}/apps/api/app/main.py` |
| `apps/api/tests/test_notes.py` | `${APP_DIR}/apps/api/tests/test_notes.py` |
| `site/homepage/index.html` | `/var/www/home/index.html` |
| `site/homepage/notes/index.html` | `/var/www/home/notes/index.html` |
| `site/homepage/experiments/` | `/var/www/home/experiments/` |
| `site/homepage/moxx.conf` | nginx 站点配置 |

传完记得 `chmod 644`，`/var/www/home` 及其子目录 `755`，否则 nginx 403。

## 七、调用示例

本地优先用密钥文件，避免密钥进 shell 历史：

```bash
KEY=$(cat .secrets/notes-api-key)

# 新建
curl -sS -X POST https://moxx.cn/api/notes \
  -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"title":"工具不该替你想，只该帮你写得下去","body":"第一段。\n\n第二段。","date":"2026-11-22"}'

# 列表
curl -sS https://moxx.cn/api/notes | python -m json.tool

# 改
curl -sS -X PATCH https://moxx.cn/api/notes/1 -H "X-API-Key: $KEY" \
  -H 'Content-Type: application/json' -d '{"title":"改过的标题"}'

# 删
curl -sS -X DELETE https://moxx.cn/api/notes/1 -H "X-API-Key: $KEY" -i

# 传图（返回 /media/xxx.png，再把这个地址写进 body）
URL=$(curl -sS -X POST https://moxx.cn/api/notes/media \
  -H "X-API-Key: $KEY" -F "file=@./screenshot.png" | python -c "import sys,json;print(json.load(sys.stdin)['url'])")
echo "$URL"
```

带图的长文一次写好：

```bash
curl -sS -X POST https://moxx.cn/api/notes \
  -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{
    "title": "把小工具的寿命写进预算",
    "date": "2026-11-22",
    "body": "## 为什么会想到这个\n\n工具也会老，某天突然跑不起来。\n\n![实验槽稳态](/media/换成本次上传返回的文件名.png)\n\n> 好的工具应该像一支顺手的笔。\n\n所以现在做东西，我会先问一句：它坏掉那天，我能不能自己修。"
  }'
```

> 正文里的换行要用 `\n`（JSON 字符串内），空行分段、`## ` 小标题、`> ` 引用、独占一行的
> `![说明](/media/x.png)` 配图——四种写法就够，不需要富文本编辑器。

## 八、故障排查

| 现象 | 多半是 |
|---|---|
| 首页点位正常但列表不变 | `/api/notes` 404 → nginx 没加 location 或没 reload |
| 写入返回 503 | 服务器上密钥没配或 `data/` 没权限 |
| 写入返回 401 | 本地密钥与服务器不一致 |
| 列表为空但页面没空白 | 库里确实没数据（返回空数组时前端显示"还没有写下什么。"） |
| 接口挂了 | 前端保留 HTML 里的三条静态兜底，页面不会开天窗 |
| 详情页一直"内容没能加载出来" | `/api/notes/{id}` 404 以外的问题 → 看 `systemctl status moxx-api` |
| 图片 404 | nginx `/media/` 的 alias 路径与实际 `DEPLOY_DIR` 不一致，或 `media/` 权限不是 755 |
| 上传返回 400 | 不是 PNG/JPEG/WebP/GIF，或文件头不对（改了扩展名也会被拒） |
| 上传返回 413 | 超过 8MB（nginx 侧 `client_max_body_size` 是 10m，后端另有 8MB 上限） |
