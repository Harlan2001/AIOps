#!/usr/bin/env bash
# ============================================================================
# AIOps 部署脚本（在 Windows 开发机上通过 WSL 执行）
#
# 作用：在开发机打包代码和前端产物，scp 到 10.253.50.112，
#       在服务器上备份、更新、重建后端镜像、重启，最后做健康检查。
#
# 用法：先进入 WSL，再执行
#   wsl
#   cd /mnt/d/Project/AI_Ops
#   bash scripts/deploy-10.253.50.112.sh doctor
#   bash scripts/deploy-10.253.50.112.sh deploy
#
# SSH 登录：默认 root@10.253.50.112，需要密码会提示输入。
# 要用别的用户名或地址时设置 AIOPS_SSH_TARGET。
#
# 其他子命令：
#   bash scripts/deploy-10.253.50.112.sh status
#   bash scripts/deploy-10.253.50.112.sh rollback                         # 列出备份标签
#   bash scripts/deploy-10.253.50.112.sh rollback aiops:0.1.0-bak-20261223-1500
#
# 子命令：
#   doctor            只检查本机和服务器的前置条件，不改任何东西
#   deploy            打包 → 上传 → 服务器备份 → 更新 → 构建 → 验证（默认）
#   status            看服务器容器状态、healthz、镜像和备份列表
#   rollback [TAG]    把后端镜像回滚到备份标签；不带 TAG 时列出可用标签
#
# 可配置的环境变量（都有默认值）：
#   AIOPS_SSH_TARGET    SSH 目标，默认 root@10.253.50.112
#   AIOPS_DEPLOY_DIR    服务器部署目录。不填时从运行中的容器自动识别
#   AIOPS_SKIP_BUILD    =1 时跳过前端构建，直接用现有 frontend/dist
#
# 注意：
#   - 脚本在 WSL 里执行，前端构建用的也是 WSL 里的 node/npm（不是 Windows 的）。
#     第一次在 WSL 构建前先在 frontend/ 下跑一次 npm ci。
#   - 服务器上 80 和 8000 端口是别的系统，本脚本只用 18000 / 18081。
#   - .env、config/*.yaml、var/kb 不在脚本里传输，首次部署请手工 scp 一次；
#     更新部署不会覆盖它们。
#   - 更新会重建后端容器，正在跑的定时采集会中断一轮，尽量避开交易时段。
# ============================================================================
set -euo pipefail

SSH_TARGET="${AIOPS_SSH_TARGET:-root@10.253.50.112}"
SSH_HOST="${SSH_TARGET##*@}"
DEPLOY_DIR="${AIOPS_DEPLOY_DIR:-}"
SKIP_BUILD="${AIOPS_SKIP_BUILD:-0}"

BACKEND_PORT=18000
FRONTEND_PORT=18081
IMAGE="aiops:0.1.0"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STAMP="$(date +%Y%m%d-%H%M)"
WORK_DIR="$(mktemp -d -t aiops-deploy-XXXXXX)"
trap 'rm -rf "$WORK_DIR"' EXIT

# 输出辅助
info() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m    ok  %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m    warn %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m    FAIL %s\033[0m\n' "$*" >&2; exit 1; }

remote() {
  # remote <bash 片段> [参数...]：在服务器上用 bash 执行，参数通过 $1 $2 ... 传入
  local script="$1"; shift
  # 不加 BatchMode：没有密钥时允许提示输入密码，第一次连接允许确认主机密钥。
  ssh -o ConnectTimeout=10 "$SSH_TARGET" bash -s -- "$@" <<<"$script"
}

health_local() {
  curl -fsS --max-time 5 "http://${SSH_HOST}:${BACKEND_PORT}/healthz" 2>/dev/null
}

# ----------------------------------------------------------------------------
# doctor：检查前置条件
# ----------------------------------------------------------------------------
cmd_doctor() {
  info "本机工具"
  for t in git node npm ssh scp tar; do
    command -v "$t" >/dev/null 2>&1 || die "本机缺少 $t"
  done
  ok "git / node / npm / ssh / scp / tar 都在"

  info "连接服务器 ${SSH_TARGET}"
  ssh -o ConnectTimeout=10 "$SSH_TARGET" 'echo connected' >/dev/null || die "SSH 连不上 ${SSH_TARGET}。检查网络，或用 AIOPS_SSH_TARGET 指定 user@host"
  ok "SSH 可达"

  info "服务器前置条件"
  remote '
    set -e
    docker compose version >/dev/null 2>&1 && echo "compose: $(docker compose version --short)" || { echo "缺少 docker compose v2"; exit 1; }
    docker inspect aiops-diagnose >/dev/null 2>&1 && echo "容器 aiops-diagnose: 在运行" || { echo "容器 aiops-diagnose 不存在（首次部署请手工按 README 操作）"; exit 1; }
    for img in ubuntu:24.04 nginx:alpine; do
      docker image inspect "$img" >/dev/null 2>&1 && echo "镜像 $img: 本地已有" || echo "镜像 $img: 本地没有！构建会失败，需要 docker load"
    done
    dir="$(docker inspect aiops-diagnose --format "{{ index .Config.Labels \"com.docker.compose.project.working_dir\" }}")"
    echo "部署目录: ${dir:-未识别}"
    [[ -n "$dir" && -d "$dir" ]] || { echo "部署目录不可用"; exit 1; }
    [[ -f "$dir/.env" ]] && echo ".env: 存在" || echo ".env: 不存在（可能只用了 config/*.yaml）"
    ls "$dir"/config/*.yaml >/dev/null 2>&1 && echo "config/*.yaml: 存在" || echo "config/*.yaml: 不存在！"
    [[ -d "$dir/var/kb/dimple" ]] && echo "var/kb/dimple: 存在" || echo "var/kb/dimple: 不存在（知识库功能不可用）"
    curl -fsS --max-time 5 -o /dev/null -w "PyPI: HTTP %{http_code}\n" https://pypi.org/simple/ || echo "PyPI: 不可达！依赖层没缓存时构建会失败"
    command -v rsync >/dev/null 2>&1 && echo "rsync: 有" || echo "rsync: 没有（脚本会改用 cp）"
  ' || die "服务器前置条件检查未通过"

  info "当前线上版本"
  health_local | sed 's/^/    /' || warn "healthz 读取失败"
  echo
}

# ----------------------------------------------------------------------------
# deploy：打包 → 上传 → 远程更新 → 验证
# ----------------------------------------------------------------------------
cmd_deploy() {
  cd "$REPO_ROOT"

  info "1/5 本机打包"
  if [[ -n "$(git status --porcelain)" ]]; then
    warn "工作区有未提交改动。git archive 只打包已提交内容，未提交的不会上服务器。"
    git status --short | sed 's/^/    /'
  fi
  git archive --format=tar.gz -o "$WORK_DIR/src.tar.gz" HEAD
  ok "代码包 src.tar.gz（HEAD=$(git rev-parse --short HEAD)）"

  if [[ "$SKIP_BUILD" != "1" ]]; then
    ( cd frontend && npm run build ) | tail -n 5 | sed 's/^/    /'
    [[ -f frontend/dist/index.html ]] || die "前端构建后没有 dist/index.html"
  fi
  [[ -f frontend/dist/index.html ]] || die "frontend/dist/index.html 不存在，先执行 npm run build"
  tar -czf "$WORK_DIR/dist.tar.gz" -C frontend dist
  ok "前端包 dist.tar.gz"

  info "2/5 上传到 ${SSH_TARGET}:/tmp"
  scp -q "$WORK_DIR/src.tar.gz" "$WORK_DIR/dist.tar.gz" "$SSH_TARGET:/tmp/"
  ok "上传完成"

  info "3/5 服务器：识别部署目录并备份"
  remote '
    set -e
    dir="$(docker inspect aiops-diagnose --format "{{ index .Config.Labels \"com.docker.compose.project.working_dir\" }}")"
    [[ -n "$dir" && -d "$dir" ]] || { echo "无法从容器识别部署目录"; exit 1; }
    cd "$dir"
    tag="aiops:0.1.0-bak-'"$STAMP"'"
    docker tag aiops:0.1.0 "$tag" 2>/dev/null || echo "aiops:0.1.0 镜像不存在，跳过镜像备份"
    mkdir -p .deploy_backup
    tar czf ".deploy_backup/before-'"$STAMP"'.tgz" frontend/dist .env config var/kb 2>/dev/null || tar czf ".deploy_backup/before-'"$STAMP"'.tgz" frontend/dist
    echo "$dir" > /tmp/aiops-deploy-dir
    echo "备份: $dir/.deploy_backup/before-'"$STAMP"'.tgz  镜像: $tag"
  ' || die "备份失败，停止"

  info "4/5 服务器：更新文件并重建"
  remote '
    set -e
    cd "$(cat /tmp/aiops-deploy-dir)"
    rm -rf /tmp/aiops-new /tmp/aiops-dist
    mkdir -p /tmp/aiops-new /tmp/aiops-dist
    tar xzf /tmp/src.tar.gz -C /tmp/aiops-new
    tar xzf /tmp/dist.tar.gz -C /tmp/aiops-dist
    [[ -f /tmp/aiops-dist/dist/index.html ]] || { echo "前端包里没有 dist/index.html"; exit 1; }

    # 代码：覆盖除这些之外的所有内容
    excl=(--exclude .git --exclude .env --exclude config --exclude var --exclude frontend/dist --exclude .deploy_backup --exclude node_modules)
    if command -v rsync >/dev/null 2>&1; then
      rsync -a "${excl[@]}" /tmp/aiops-new/ ./
    else
      (cd /tmp/aiops-new && find . -type d \( -name .git -o -name node_modules \) -prune -o \
         ! -path "./.env" ! -path "./config/*" ! -path "./var/*" ! -path "./frontend/dist/*" -type f -print0 \
         | cpio -pdm0 --quiet "$PWD" 2>/dev/null ) || { echo "没有 rsync 也没有 cpio，请手工安装 rsync"; exit 1; }
    fi

    # 前端：清空 dist 内容再复制。不删除 dist 目录本身，避免 bind mount 失效。
    mkdir -p frontend/dist
    find frontend/dist -mindepth 1 -delete
    cp -a /tmp/aiops-dist/dist/. frontend/dist/
    [[ -f frontend/dist/index.html ]] || { echo "dist 替换后没有 index.html"; exit 1; }
    echo "文件更新完成"

    docker compose up -d --build aiops 2>&1 | tail -n 20
    docker compose restart nginx
    echo "容器已重建"
  ' || die "服务器更新失败。可用 rollback 子命令回到备份镜像"

  info "5/5 验证"
  local i result
  for i in $(seq 1 30); do
    if result="$(health_local)"; then break; fi
    sleep 4
  done
  [[ -n "${result:-}" ]] || die "18000/healthz 在 120 秒内没有返回。到服务器执行 docker compose logs --tail=100 aiops 看原因"
  echo "    $result"
  echo "$result" | grep -q '"status":"ok"' || die "healthz status 不是 ok"
  echo "$result" | grep -q '"ok":true' || warn "诊断库 gauss.ok=false，查库类规则会降级。检查 .env 的 AIOPS_DB_*"
  curl -fsS --max-time 5 "http://${SSH_HOST}:${FRONTEND_PORT}/" | grep -o '<title>[^<]*</title>' | sed 's/^/    前端 /'
  curl -fsS --max-time 5 "http://${SSH_HOST}:${FRONTEND_PORT}/healthz" | grep -q '"status":"ok"' || warn "18081 的 /healthz 代理异常，检查 nginx 容器"
  ok "部署完成。备份在服务器 <部署目录>/.deploy_backup/，镜像备份 aiops:0.1.0-bak-${STAMP}"
  echo "    浏览器打开 http://${SSH_HOST}:${FRONTEND_PORT}/ 并 Ctrl+F5 强制刷新"
}

# ----------------------------------------------------------------------------
# status
# ----------------------------------------------------------------------------
cmd_status() {
  info "容器"
  remote 'cd "$(docker inspect aiops-diagnose --format "{{ index .Config.Labels \"com.docker.compose.project.working_dir\" }}")" && docker compose ps' || die "读取失败"
  info "healthz"
  health_local | sed 's/^/    /' || warn "读取失败"
  info "镜像与备份"
  remote 'docker images aiops --format "table {{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.CreatedSince}}"; d="$(docker inspect aiops-diagnose --format "{{ index .Config.Labels \"com.docker.compose.project.working_dir\" }}")"; echo; ls -1t "$d"/.deploy_backup 2>/dev/null | head -n 5 || echo "没有文件备份"'
}

# ----------------------------------------------------------------------------
# rollback [TAG]
# ----------------------------------------------------------------------------
cmd_rollback() {
  local tag="${1:-}"
  if [[ -z "$tag" ]]; then
    info "可用的备份镜像标签（在服务器上）"
    remote 'docker images aiops --format "{{.Repository}}:{{.Tag}}  {{.CreatedSince}}" | grep -- -bak- | sort' || true
    echo
    echo "用法：$0 rollback aiops:0.1.0-bak-YYYYMMDD-HHMM"
    return
  fi
  info "回滚后端镜像到 ${tag}"
  remote '
    set -e
    docker image inspect "$1" >/dev/null || { echo "镜像 $1 不存在"; exit 1; }
    cd "$(docker inspect aiops-diagnose --format "{{ index .Config.Labels \"com.docker.compose.project.working_dir\" }}")"
    docker tag "$1" aiops:0.1.0
    docker compose up -d --no-build aiops
    echo "已用 $1 重建容器"
  ' "$tag" || die "回滚失败"
  sleep 8
  health_local | sed 's/^/    /' || warn "healthz 读取失败"
  ok "回滚完成。前端和配置如需回滚，从 .deploy_backup/before-*.tgz 手工恢复"
}

# ----------------------------------------------------------------------------
case "${1:-deploy}" in
  doctor)   cmd_doctor ;;
  deploy)   cmd_deploy ;;
  status)   cmd_status ;;
  rollback) shift; cmd_rollback "$@" ;;
  -h|--help|help) sed -n '2,40p' "$0" ;;
  *) die "未知子命令：$1。可用：doctor | deploy | status | rollback" ;;
esac
