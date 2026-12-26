#!/usr/bin/env bash
set -euo pipefail
umask 077

main() {
    if (( EUID != 0 )); then
        echo "请使用 root 登录 VPS 后执行。" >&2
        exit 1
    fi
    local mode=${1:-install} sid='' revision='d2d979036e1a412686710b16766edf96bcab7b3c'
    local state=/var/lib/clash-sub-api
    case "$mode" in
        install)
            if [[ -e $state/snapshot.json ]]; then
                echo '已检测到现有部署，未修改。更新请使用 --update。'
                exit 0
            fi
            source /etc/os-release
            [[ $ID == ubuntu && $VERSION_ID == 24.04 && $(uname -m) == x86_64 ]] || {
                echo '需要 Ubuntu 24.04 x86_64 双栈 VPS。'; exit 1;
            }
            exec </dev/tty
            read -r -p '输入 HostHatch 控制台 /servers/ 后的服务器 ID：' sid
            [[ $sid =~ ^[a-zA-Z0-9_-]+$ ]] || { echo '无效 ID'; exit 1; }
            mode=init
            ;;
        --links)
            exec </dev/tty
            [[ -s $state/links.txt ]] || { echo '此服务器没有保存链接。'; exit 1; }
            cat "$state/links.txt" >/dev/tty
            exit 0 ;;
        --authorize) exec </dev/tty ;;
        --update|--check|--dry-run) mode=${mode#--} ;;
        *) echo 'Usage: install.sh [--dry-run|--check|--update|--links|--authorize]'; exit 2 ;;
    esac
    work=$(mktemp -d /var/tmp/ht.XXXXXXXXXX)
    trap 'rm -rf -- "$work"' EXIT
    cd "$work"
    curl --proto '=https' --retry 3 --max-time 120 -fsSL "https://codeload.github.com/densw/HT/tar.gz/$revision" -o ht.tgz
    echo 'dc43aa83d5ce6ae5513c6c432563c89b8cce085fa0f7432e332babbbe25e8493  ht.tgz' | sha256sum -c -
    tar -xzf ht.tgz --strip-components=1 --no-same-owner
    if [[ $mode == --authorize ]]; then
        python3 deploy/authorize.py
        exit 0
    fi
    bash deploy/install.sh "$mode" "$sid"
    if [[ $mode == init ]]; then
        mapfile -t urls < "$state/links.txt"
        printf '\n请私下保存以下链接\n面板  %s\n公网订阅  %s\n内置 Tailscale 订阅  %s\n系统 Tailscale 订阅  %s\n' "${urls[@]}" >/dev/tty
    fi
}
main "$@"
