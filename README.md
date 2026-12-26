# HT · Hosthatch

在一台新 VPS 上部署个人订阅、HTTPS 面板、流量与到期日同步、三种测速和东京节点。Windows 和 Mac 共用订阅 URL，无需克隆项目或运行部署脚本。

## 新 VPS 一键安装

以 root 身份 SSH 登录新 VPS，在 Bash 终端中执行一行。

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh)
```

**适用环境**　全新的 HostHatch Ubuntu 24.04 x86_64，具有公网 IPv4 和 IPv6，已安装 curl，可访问 GitHub、Ubuntu 软件源、Tailscale、PyPI 和 Let's Encrypt。默认节点标为东京。请先确认空闲端口并保留管理 SSH 入口。脚本不调整云防火墙。

| 开放范围 | 端口 | 用途 |
| --- | --- | --- |
| 公网 | TCP 80 | IP 证书申请和续签，保持可达 |
| 公网 IPv4 | TCP 8443 | HTTPS 面板和订阅 |
| 公网双栈及 Tailscale | TCP 443 | REALITY |
| 公网 | UDP 8443 / 8444 | Hysteria2 IPv4 / IPv6 |
| 仅 Tailscale | TCP 2222 | 单独授权的 SSH 转发，无交互 Shell |
| 仅回环 | TCP 18797 | 本地 API，无需开放 |

首次安装由终端依次引导完成。安装脚本以 root 运行，建议先[检查脚本](install.sh)并做好新机快照。

1. 输入 HostHatch 控制台网址中 `/servers/` 后的服务器 ID，确认同意证书协议。
2. 打开终端给出的 Tailscale 官方授权链接，让 VPS 加入自己的网络。还没有电脑设备时，SSH 白名单直接回车跳过。
3. 在已登录的 HostHatch 控制台打开开发者工具，从网络面板中服务器详情请求的 Cookie 请求头复制值。仅在自己可信 VPS 的隐藏提示中粘贴，不含字段名。Cookie 具有账户权限，VPS 通过 systemd-creds 加密保存。不要放入命令、Issue 或聊天中。
4. 安装完成后保存终端显示的面板和订阅链接。链接含访问凭据，请勿分享或截图公开。每台 VPS 独立生成密钥、证书和订阅令牌。

## Windows 和 macOS

安装 Clash Verge Rev，在 **订阅 → 导入** 中粘贴一条 URL，启用该订阅并按需打开系统代理。面板顶部的 **Tailscale 配置** 可以复制前两种订阅。

| 选择 | 使用场景 |
| --- | --- |
| 公网订阅 | 新电脑直接使用。4 个公网节点，保留 695 条分流规则，无 SSH 私钥 |
| 内置 Tailscale 订阅 | 支持 Tailscale 的 Mihomo 内核。10 个节点及一个内置 Tailscale 出站 |
| 系统 Tailscale 订阅 | 已安装并登录官方系统客户端，沿用 10 个节点的默认订阅 |

### 内置登录

使用支持 [Tailscale 出站的 Mihomo](https://github.com/MetaCubeX/mihomo/blob/v1.19.33/adapter/outbound/tailscale.go)。首次导入后打开 Clash 信息级日志，测试一个 Tailscale REALITY 节点，搜索 Tailscale 登录网址，在浏览器中授权到与 VPS 相同的网络。授权后重新测试。每台电脑独立登录，订阅不下发共享 Tailscale 登录密钥。部分内核不支持此类型或不显示登录日志，可改用公网或系统订阅。SSH 节点还需要服务器端授权。

## 维护

以下命令在 VPS 的 root Bash 终端执行。再次运行默认安装命令不会覆盖已有订阅。

```bash
# 重新查看本安装器生成的私有链接
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --links

# 追加允许 SSH 转发的同账户设备，仅适用于本安装器新建的专用转发账户
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --authorize

# 检查 HTTPS、订阅、流量、桌面助手和服务状态
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --check

# 更新面板及采集服务，保留节点、密钥和 Nginx 配置
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --update

# 在已安装 python3-yaml、OpenSSL 和 ssh-keygen 的 Ubuntu 上演练配置生成
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --dry-run
```

更新前会备份应用和相关服务单元到 `/var/backups/hosthatch.*`。首次安装失败可能留下软件、证书或服务，排查后可恢复新机快照再试。演练不会申请真实证书、授权设备或验证公网端口。

账单在打开面板和每小时同步，采集失败时显示上次记录。HostHatch 返回的是合计用量，订阅用下载字段表示合计。服务器网卡统计单独计算。测速消耗流量，浏览器到外网的测速遵循当前设备的 VPN 和分流设置。

### 更新过期的控制台 Cookie

在 VPS 的 root Bash 中执行，输入新 Cookie。确认采集成功后刷新面板。

```bash
read -rsp 'HostHatch Cookie > ' cookie
echo
printf %s "$cookie" | systemd-creds encrypt --name=hosthatch - /etc/credstore.encrypted/hosthatch.new &&
mv -f /etc/credstore.encrypted/hosthatch.new /etc/credstore.encrypted/hosthatch &&
systemctl start hosthatch-meter.service
unset cookie
systemctl status hosthatch-meter.service --no-pager
```

## 项目结构

- `install.sh` 下载固定提交并校验 SHA-256。修改部署内容后需先提交源码，再更新入口内的提交号和压缩包摘要。
- `app/` 包括网页、订阅 API、测速和账单采集。
- `deploy/` 包括首次安装、生成密钥、授权、升级和检查。安装时下载上游 Mihomo v1.19.33 与 Hysteria v2.13.0，校验摘要后使用。
- `templates/` 包括 Nginx、systemd 及无凭据节点和规则模板。
- `desktop/` 包括系统 Tailscale 的可选助手。
- `tests/` 包括订阅回归测试和临时配置演练。
