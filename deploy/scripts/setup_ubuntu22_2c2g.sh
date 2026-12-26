#!/usr/bin/env bash
# 仅供专用 Ubuntu 主机。演练不探测或修改主机，不下载软件。
set -euo pipefail

die() { printf '停止：%s\n' "$*" >&2; exit 1; }
usage() {
    echo "用法：bash $0 [--dry-run] [--with-deadsnakes] [--enable-ufw]"
    echo "默认不添加第三方软件源、不启用尚未启用的防火墙。"
}

dry_run=0
with_deadsnakes=0
enable_ufw=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) dry_run=1 ;;
        --with-deadsnakes) with_deadsnakes=1 ;;
        --enable-ufw) enable_ufw=1 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

install_packages() {
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    if ! python3.12 -c 'import ensurepip, venv' 2>/dev/null; then
        if ! apt-cache show python3.12-venv >/dev/null 2>&1; then
            (( with_deadsnakes )) || die '需先提供系统可用的 Python 3.12 和 venv，或审核 PPA 后加 --with-deadsnakes 重试。'
            apt-get install -y software-properties-common
            add-apt-repository -y ppa:deadsnakes/ppa
            apt-get update
        fi
        apt-get install -y python3.12 python3.12-venv
    fi
    python3.12 -c 'import ensurepip, venv'
    apt-get install -y nginx ufw curl logrotate ca-certificates iproute2
}

# 只写新的专用配置。遇到同名文件有差异或符号链接时保留现场。
install_setting() {
    local path=$1 content=$2
    shift 2
    if [[ -e $path || -L $path ]]; then
        [[ -f $path && ! -L $path ]] || die "请先核对已有配置 $path"
        cmp -s "$path" <(printf '%s\n' "$content") || die "请先核对已有配置 $path"
        return
    fi
    (set -C; printf '%s\n' "$content" > "$path")
    if (( $# )); then "$@"; fi
}

configure_swap() {
    local active
    active=$(swapon --noheadings --show=NAME)
    if [[ -z $active ]]; then
        if [[ -e /swapfile || -L /swapfile ]]; then
            [[ -f /swapfile && ! -L /swapfile && $(stat -c '%u:%a:%h' /swapfile) == 0:600:1 &&
                $(blkid -p -s TYPE -o value /swapfile) == swap ]] ||
                die '已有 /swapfile 未通过安全检查，请人工核对。'
        else
            (( $(df -Pm / | awk 'NR == 2 {print $4}') >= 4096 )) || die '磁盘空余不足 4 GiB。'
            (umask 077; dd if=/dev/zero of=/swapfile bs=1M count=2048 conv=excl status=none)
            chmod 600 /swapfile
            mkswap /swapfile
        fi
        swapon /swapfile
        if ! grep -Eq '^[[:space:]]*/swapfile[[:space:]]+' /etc/fstab; then
            printf '\n/swapfile none swap sw 0 0\n' >> /etc/fstab
        fi
    fi
    install_setting /etc/sysctl.d/90-keymind.conf 'vm.swappiness=10'
    sysctl -w vm.swappiness=10
}

prepare_directories() {
    if ! getent passwd keymind >/dev/null; then
        useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin keymind
    fi
    [[ $(id -u keymind) -gt 0 && $(id -u keymind) -lt 1000 && $(id -Gn keymind) == keymind &&
        $(getent passwd keymind | cut -d: -f7) == /usr/sbin/nologin ]] || die '已有 keymind 账号不符合专用服务账号要求。'
    local dir
    for dir in /opt/keymind /etc/keymind /srv/keymind /srv/keymind/releases \
        /var/lib/keymind /var/lib/keymind/feedback /var/cache/keymind /var/cache/keymind/vectors; do
        [[ ! -L $dir ]] || die "请先核对符号链接 $dir"
    done
    install -d -o root -g root -m 0750 /etc/keymind
    install -d -o root -g keymind -m 0750 /opt/keymind /srv/keymind /var/lib/keymind /var/cache/keymind
    install -d -o root -g keymind -m 2750 /srv/keymind/releases
    install -d -o keymind -g keymind -m 0750 /var/lib/keymind/feedback /var/cache/keymind/vectors
}

configure_journal() {
    local dir=/etc/systemd/journald.conf.d
    [[ ! -L $dir ]] || die "请先核对符号链接 $dir"
    mkdir -p "$dir"
    install_setting "$dir/90-keymind.conf" $'[Journal]\nSystemMaxUse=300M\nSystemKeepFree=2G\nRuntimeMaxUse=64M' \
        systemctl restart systemd-journald
}

configure_firewall() {
    local connection=${SSH_CONNECTION:-} rules
    export LC_ALL=C
    # 在已有访问策略上追加 allow 可能扩大管理入口，先交给维护者核对。
    rules=$(ufw show added)
    if awk '/^ufw / && !/^ufw allow (22|80|443)\/tcp$/ {found=1} END {exit !found}' <<< "$rules"; then
        die '已有自定义 UFW 规则，请保留现有 SSH 入口并手动核对端口。'
    fi
    ufw allow 22/tcp
    ufw allow 80/tcp
    ufw allow 443/tcp
    if (( enable_ufw )) && [[ $(ufw status) != "Status: active"* ]]; then
        [[ -z $connection || ${connection##* } == 22 ]] || die '当前 SSH 使用非标准端口，不启用 UFW。'
        [[ $(sshd -T | awk '$1 == "port" {print $2}') == 22 ]] || die '无法确认 SSH 配置仅使用 22 端口。'
        ss -Hltnp 'sport = :22' | grep -F sshd >/dev/null || die '未确认 sshd 正在监听 22 端口。'
        ufw --force enable
    fi
    ufw status
}

step() {
    printf '%s\n' "$1"
    if (( ! dry_run )); then "$2"; fi
}

if (( dry_run )); then
    echo '仅演练，以下步骤不会执行。'
else
    (( EUID == 0 )) || die '请使用 sudo bash 运行。'
    source /etc/os-release
    [[ $ID == ubuntu && $VERSION_ID == 22.04 && $(getconf LONG_BIT) == 64 ]] || die '需要 Ubuntu 22.04 64 位。'
    umask 022
fi
step "安装 Python 3.12、venv、Nginx、UFW、curl 和 logrotate（允许添加 deadsnakes PPA=$with_deadsnakes）。" install_packages
step '无活动交换区时准备 2 GiB /swapfile，设置 vm.swappiness=10。' configure_swap
step '创建 keymind 服务账号，隔离只读代码与快照、可写反馈与向量缓存。' prepare_directories
step '限制全机 journald 持久日志为 300 MiB、内存日志为 64 MiB。' configure_journal
step "添加 UFW 规则 22/80/443 TCP（检查 SSH 后启用 UFW=$enable_ufw）。" configure_firewall
