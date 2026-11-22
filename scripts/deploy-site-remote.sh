#!/usr/bin/env bash
# 在服务器上执行。由 deploy-site.sh 连同文件一起打成包上传，不要单独运行。
#
# 读同目录的 flags 文件（每行一个：site / api / nginx）。
# 设计目标是**把一次部署压到两次云调用**：1 次 upload + 1 次 exec。
set -euo pipefail

D="$(cd "$(dirname "$0")" && pwd)"
FLAGS="$D/flags"
has() { grep -qx "$1" "$FLAGS" 2>/dev/null; }
NEED_RESTART=0

if has site; then
    echo "== 站点 =="
    mkdir -p /var/www/home/notes /var/www/home/experiments
    cp -a "$D/site/." /var/www/home/
    find /var/www/home -type d -exec chmod 755 {} \;
    find /var/www/home -type f -exec chmod 644 {} \;
    ls -l /var/www/home/index.html | awk '{print "  index.html", $5, "bytes"}'
fi

if has api; then
    echo "== 后端 =="
    cp -a "$D/api/." /opt/moxx/apps/api/app/
    chmod 644 /opt/moxx/apps/api/app/*.py
    ls -l /opt/moxx/apps/api/app/notes_*.py | awk '{print "  ", $9, $5, "bytes"}'
    NEED_RESTART=1
fi

if has nginx; then
    echo "== nginx =="
    BK="/etc/nginx/conf.d/moxx.conf.bak-$(date +%Y%m%d-%H%M%S)"
    cp /etc/nginx/conf.d/moxx.conf "$BK"
    cp "$D/nginx/moxx.conf" /etc/nginx/conf.d/moxx.conf
    if nginx -t 2>/tmp/ngx.err; then
        systemctl reload nginx
        echo "  配置校验通过，已 reload；备份 $BK"
    else
        cp "$BK" /etc/nginx/conf.d/moxx.conf
        echo "  配置校验失败，已回滚："
        cat /tmp/ngx.err
        exit 1
    fi
fi

if [ "$NEED_RESTART" = "1" ]; then
    echo "== 重启后端 =="
    systemctl restart moxx-api
    sleep 2
    printf '  moxx-api: '; systemctl is-active moxx-api
fi

echo "== 自检 =="
for u in \
    "https://moxx.cn/" \
    "https://moxx.cn/api/notes" \
    "https://moxx.cn/notes/" \
    "https://moxx.cn/experiments/density/"
do
    printf '  %-40s ' "$u"
    curl -s -o /dev/null -w '%{http_code}\n' "$u"
done

cd /
rm -rf "$D"
rm -f "${D}.tgz"
echo "=== 部署完成 ==="
