#!/usr/bin/env bash
set -euo pipefail
umask 077

main() {
    if (( EUID != 0 )); then
        echo "请使用 root 登录 VPS 后执行。" >&2
        exit 1
    fi
    local mode=${1:-install} sid='' revision='881a0ed56e2a927f6616f580932d17c2571ef9eb'
    local state=/var/lib/clash-sub-api
    show_links() {
        local urls
        urls=$(python3 -B /opt/clash-sub-api/panel_access.py links) || return 1
        mapfile -t urls <<< "$urls"
        printf '\n请私下保存，面板链接拥有管理权限\n订阅地址  %s\n面板地址  %s\n' "${urls[0]}" "${urls[1]}" >/dev/tty
    }
    case "$mode" in
        install)
            if [[ -e $state/snapshot.json ]]; then
                if [[ -f /opt/clash-sub-api/panel_access.py ]]; then show_links; else echo '已安装旧版，请使用 --update 升级。'; fi
                exit 0
            fi
            source /etc/os-release
            [[ $ID == ubuntu && $VERSION_ID == 24.04 && $(uname -m) == x86_64 ]] || {
                echo '需要 Ubuntu 24.04 x86_64 双栈 VPS。'; exit 1;
            }
            exec </dev/tty
            mode=init
            ;;
        --links|--setup)
            [[ -f /opt/clash-sub-api/panel_access.py ]] || { echo '请先安装或使用 --update 升级。'; exit 1; }
            show_links
            exit 0 ;;
        --authorize) exec </dev/tty ;;
        --update|--check|--dry-run) mode=${mode#--} ;;
        *) echo 'Usage: install.sh [--dry-run|--check|--update|--links|--authorize|--setup]'; exit 2 ;;
    esac
    work=$(mktemp -d /var/tmp/ht.XXXXXXXXXX)
    trap 'rm -rf -- "$work"' EXIT
    cd "$work"
    curl --proto '=https' --retry 3 --max-time 120 -fsSL "https://codeload.github.com/densw/HT/tar.gz/$revision" -o ht.tgz
    echo '681c1e41439eab3fd471d90c4fae285cc21825faf5ac574581c0670f0ef67fb6  ht.tgz' | sha256sum -c -
    tar -xzf ht.tgz --strip-components=1 --no-same-owner
    if [[ $mode == --authorize ]]; then
        python3 deploy/authorize.py
        exit 0
    fi
    bash deploy/install.sh "$mode" "$sid"
    if [[ $mode == init || ( $mode == update && -t 1 ) ]]; then show_links; fi
}
main "$@"
