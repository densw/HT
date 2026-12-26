#!/bin/bash
# macOS system Bash 3.2 and the official Tailscale client.
target='__TAIL4__'
check=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        -Target|--target) [ "$#" -ge 2 ] || exit 2; target=$2; shift 2 ;;
        -Check|--check) check=1; shift ;;
        *) echo '用法：Hosthatch-Tailscale.command [-Target VPS地址] [-Check]' >&2; exit 2 ;;
    esac
done

cli=$(command -v tailscale)
[ -x "$cli" ] || cli=/Applications/Tailscale.app/Contents/MacOS/Tailscale
if [ ! -x "$cli" ]; then
    echo '请安装并打开官方 Tailscale 客户端，再运行本助手。https://tailscale.com/download/mac' >&2
    exit 2
fi
if [[ "$target" == __* ]] && [ "$check" -eq 0 ]; then
    read -r -p '输入 VPS 的 Tailscale IPv4 地址：' target || exit 2
fi
octet='(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])'
pattern="^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.$octet\.$octet$"
if ! [[ "$target" =~ $pattern ]]; then
    echo '请用 -Target 指定 VPS 的 Tailscale IPv4 地址。' >&2
    exit 2
fi

test_vps() {
    echo "正在检测 VPS  $target"
    "$cli" ping --c=2 --timeout=4s "$target"
}

while true; do
    state=$("$cli" status --json 2>/dev/null | /usr/bin/plutil -extract BackendState raw -o - -- - 2>/dev/null) || state=''
    printf '\nHosthatch · Tailscale    VPS  %s\n' "$target"
    case "$state" in
        Running) label='已连接' ;;
        Stopped) label='已断开' ;;
        NeedsLogin) label='等待登录' ;;
        NeedsMachineAuth) label='等待管理员批准设备' ;;
        Starting) label='正在连接' ;;
        '') label='无法读取状态，请检查 Tailscale 客户端是否正在运行。' ;;
        *) label=$state ;;
    esac
    echo "当前状态  $label"
    if [ "$state" = Running ]; then
        echo '本机地址'
        "$cli" ip
    fi
    if [ "$check" -eq 1 ]; then
        [ "$state" = Running ] || exit 1
        test_vps
        exit $?
    fi
    echo '1 登录或添加账户    2 连接当前账户    3 测试 VPS    4 刷新状态    0 退出'
    read -r -p '请选择：' action || exit 0
    case "$action" in
        1)
            echo '请在 Tailscale 官方页面完成授权，使用与 VPS 相同的网络。添加账户可能切换当前网络。'
            "$cli" login ;;
        2)
            case "$state" in
                Stopped) "$cli" up ;;
                Running) echo '已连接。' ;;
                *) echo '请先完成登录并确认设备已获批准。' ;;
            esac ;;
        3)
            if [ "$state" = Running ]; then test_vps; else echo '请先连接 Tailscale。'; fi ;;
        4) ;;
        0) exit 0 ;;
        *) echo '请输入 0 到 4。' ;;
    esac
done
