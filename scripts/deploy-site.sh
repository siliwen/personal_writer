#!/usr/bin/env bash
# 站点 / 后端的小步部署 —— 一次部署只花两次阿里云调用（1 upload + 1 exec）。
#
# 用法：
#   bash scripts/deploy-site.sh                  # 只发站点（index.html / notes / experiments）
#   bash scripts/deploy-site.sh --api            # 站点 + 后端 app/*.py
#   bash scripts/deploy-site.sh --api --nginx    # 再加 nginx 配置
#   bash scripts/deploy-site.sh --dry-run        # 只打包、打印将要执行的命令，不上传
#
# 为什么不逐个文件传：workbench 的 upload/exec/download 每次都会开一个云端会话，
# 会话有并发上限、且释放很慢（实测十几分钟后才恢复）。逐文件上传 10 个文件 =
# 10 个会话，很容易把额度耗尽、报 Forbidden.SessionLimit。
# 这里把「所有文件 + 一个执行脚本」打进一个包，只上传一次、只执行一次。
set -euo pipefail

INSTANCE="${MOXX_INSTANCE:-i-bp16w2dei36gapux2ew9}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$ROOT/.cache/deploy-stage"
PKG="$ROOT/.cache/moxx-site.tgz"
REMOTE_PKG="/tmp/moxx-site.tgz"

DO_SITE=1
DO_API=0
DO_NGINX=0
DRY_RUN=0

for arg in "$@"; do
    case "$arg" in
        --api)     DO_API=1 ;;
        --nginx)   DO_NGINX=1 ;;
        --site)    DO_SITE=1 ;;
        --dry-run) DRY_RUN=1 ;;
        *) echo "未知参数：$arg"; exit 1 ;;
    esac
done

echo "== 1/4 组包 =="
rm -rf "$STAGE"
mkdir -p "$STAGE/site"

cp -a "$ROOT/site/homepage/index.html" "$STAGE/site/"
cp -a "$ROOT/site/homepage/notes" "$STAGE/site/"
cp -a "$ROOT/site/homepage/experiments" "$STAGE/site/"
cp -a "$ROOT/scripts/deploy-site-remote.sh" "$STAGE/remote.sh"

: > "$STAGE/flags"
[ "$DO_SITE" = "1" ] && echo site >> "$STAGE/flags"
[ "$DO_API" = "1" ] && echo api >> "$STAGE/flags"

if [ "$DO_API" = "1" ]; then
    mkdir -p "$STAGE/api"
    cp -a "$ROOT/apps/api/app/notes_store.py" "$STAGE/api/"
    cp -a "$ROOT/apps/api/app/notes_routes.py" "$STAGE/api/"
    cp -a "$ROOT/apps/api/app/main.py" "$STAGE/api/"
fi

if [ "$DO_NGINX" = "1" ]; then
    mkdir -p "$STAGE/nginx"
    cp -a "$ROOT/site/homepage/moxx.conf" "$STAGE/nginx/"
    echo nginx >> "$STAGE/flags"
fi

# 统一成 LF：服务器上是 Linux，CRLF 会让 shell 脚本直接报错
python - "$STAGE" <<'PY' 2>/dev/null || true
import pathlib, sys
base = pathlib.Path(sys.argv[1])
for p in base.rglob("*"):
    if p.is_file() and p.suffix in {".sh", ".conf", ".html", ".js", ".py"}:
        raw = p.read_bytes()
        if b"\r\n" in raw:
            p.write_bytes(raw.replace(b"\r\n", b"\n"))
PY

find "$STAGE" -type f -exec chmod 644 {} \;
find "$STAGE" -name "*.sh" -exec chmod 755 {} \;

tar -czf "$PKG" -C "$STAGE" .
echo "  包体积 $(wc -c < "$PKG") 字节，内容："
tar -tzf "$PKG" | sed 's/^/    /'
echo "  flags: $(tr '\n' ' ' < "$STAGE/flags")"

# workbench 跑在 MSYS_NO_PATHCONV=1 下，本地路径必须给 Windows 形式（D:/...），
# 否则 /d/AI_talk/... 不会被 Git Bash 自动转换，云端会判为无效路径。
LOCAL_PKG="$(cygpath -m "$PKG" 2>/dev/null || printf '%s' "$PKG")"

EXEC_CMD="rm -rf /tmp/moxx-apply && mkdir -p /tmp/moxx-apply && tar xzf $REMOTE_PKG -C /tmp/moxx-apply && bash /tmp/moxx-apply/remote.sh"

if [ "$DRY_RUN" = "1" ]; then
    echo "$EXEC_CMD" > "$ROOT/.cache/deploy-last-command.txt"
    echo
    echo "== dry-run：以下命令已写入 .cache/deploy-last-command.txt =="
    echo "MSYS_NO_PATHCONV=1 workbench upload \"$LOCAL_PKG\" \"$REMOTE_PKG\" --instance-id $INSTANCE -f"
    echo "MSYS_NO_PATHCONV=1 workbench exec --instance-id $INSTANCE --timeout 180 --command \"$EXEC_CMD\""
    exit 0
fi

echo
echo "== 2/4 上传（第 1 次云调用）=="
MSYS_NO_PATHCONV=1 workbench upload "$LOCAL_PKG" "$REMOTE_PKG" --instance-id "$INSTANCE" -f 2>&1 \
    | tr '\r' '\n' | grep -v "Preparing\|Uploading\|%" | tail -2

echo
echo "== 3/4 执行（第 2 次云调用）=="
MSYS_NO_PATHCONV=1 workbench exec --instance-id "$INSTANCE" --timeout 180 --command "$EXEC_CMD" 2>&1 | tail -30

echo
echo "== 4/4 完成 =="
echo "  本次云调用：2 次（1 upload + 1 exec）"
