#!/usr/bin/env bash
set -euo pipefail
umask 077

main() {
    if (( EUID != 0 )); then
        echo "请使用 root 登录 VPS 后执行。" >&2
        exit 1
    fi
    local mode=${1:-install} sid='' revision='315e37dedded30078a3f1cce9416e6dee612f73a'
    local state=/var/lib/clash-sub-api
    case "$mode" in
        install)
            if [[ -e $state/snapshot.json ]]; then
                echo '已检测到现有部署，未修改。日常管理请打开面板中的管理设置，升级请用 --update。'
                exit 0
            fi
            source /etc/os-release
            [[ $ID == ubuntu && $VERSION_ID == 24.04 && $(uname -m) == x86_64 ]] || {
                echo '需要 Ubuntu 24.04 x86_64 双栈 VPS。'; exit 1;
            }
            exec </dev/tty
            mode=init
            ;;
        --links)
            exec </dev/tty
            [[ -s $state/links.txt ]] || { echo '此服务器没有保存链接。'; exit 1; }
            sed '1s/?.*$//' "$state/links.txt" >/dev/tty
            exit 0 ;;
        --authorize) exec </dev/tty ;;
        --setup|--update|--check|--dry-run) mode=${mode#--} ;;
        *) echo 'Usage: install.sh [--dry-run|--check|--update|--links|--authorize|--setup]'; exit 2 ;;
    esac
    work=$(mktemp -d /var/tmp/ht.XXXXXXXXXX)
    trap 'rm -rf -- "$work"' EXIT
    cd "$work"
    curl --proto '=https' --retry 3 --max-time 120 -fsSL "https://codeload.github.com/densw/HT/tar.gz/$revision" -o ht.tgz
    echo '69c7c8412c80db1dd3f94a367ddbeed898d24ed0ee67b3c001e5233c76f16613  ht.tgz' | sha256sum -c -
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
