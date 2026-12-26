#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Target = '__TAIL4__',
    [switch]$Check
)

$cli = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (-not (Test-Path -LiteralPath $cli -PathType Leaf)) {
    $cli = (Get-Command tailscale.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
}
if (-not $cli) {
    Write-Warning '请安装并打开官方 Tailscale 客户端，再运行本助手。https://tailscale.com/download/windows'
    exit 2
}

# Limit the connectivity check to a single Tailscale IPv4 address.
$octet = '(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])'
$targetPattern = "^100\.(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.$octet\.$octet\z"
if ($Target -notmatch $targetPattern) {
    if ($Check -or $Target -notlike '__*') {
        Write-Warning '请用 -Target 指定 VPS 的 Tailscale IPv4 地址。'
        exit 2
    }
    $Target = Read-Host '输入 VPS 的 Tailscale IPv4 地址'
    if ($Target -notmatch $targetPattern) { Write-Warning '地址无效。'; exit 2 }
}

function Get-HosthatchTailState {
    try {
        $json = & $cli status --json 2>$null | Out-String
        $state = $json | ConvertFrom-Json -ErrorAction Stop
        if ($state.BackendState) { return $state }
    } catch {}
    return $null
}

function Test-HosthatchTailConnection {
    Write-Host "正在检测 VPS  $Target"
    & $cli ping --c=2 --timeout=4s $Target | Out-Host
    return ($LASTEXITCODE -eq 0)
}

while ($true) {
    $state = Get-HosthatchTailState
    Write-Host "`nHosthatch · Tailscale    VPS  $Target" -ForegroundColor Cyan
    if ($state) {
        $labels = @{Running='已连接'; Stopped='已断开'; NeedsLogin='等待登录'; NeedsMachineAuth='等待管理员批准设备'; Starting='正在连接'}
        $label = $labels[$state.BackendState]
        if (-not $label) { $label = $state.BackendState }
        Write-Host "当前状态  $label"
        if ($state.TailscaleIPs) { Write-Host "本机地址  $($state.TailscaleIPs -join '  ')" }
    } else {
        Write-Warning '无法读取状态，请检查 Tailscale 客户端是否正在运行。'
    }
    if ($Check) {
        if ($state.BackendState -ne 'Running') { exit 1 }
        if (Test-HosthatchTailConnection) { exit 0 }
        exit 1
    }
    Write-Host '1 登录或添加账户    2 连接当前账户    3 测试 VPS    4 刷新状态    0 退出'
    switch (Read-Host '请选择') {
        '1' {
            Write-Host '请在 Tailscale 官方页面完成授权，使用与 VPS 相同的网络。添加账户可能切换当前网络。'
            & $cli login
        }
        '2' {
            if ($state.BackendState -eq 'Stopped') { & $cli up }
            elseif ($state.BackendState -eq 'Running') { Write-Host '已连接。' }
            else { Write-Host '请先完成登录并确认设备已获批准。' }
        }
        '3' {
            if ($state.BackendState -eq 'Running') { [void](Test-HosthatchTailConnection) }
            else { Write-Host '请先连接 Tailscale。' }
        }
        '4' {}
        '0' { exit 0 }
        default { Write-Host '请输入 0 到 4。' }
    }
}
