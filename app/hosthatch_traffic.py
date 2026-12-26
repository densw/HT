"""Fetch HostHatch bandwidth. Python 3.9+, no third-party packages.

PowerShell:
    $env:HOSTHATCH_SESSIONID = 'your sessionid'
    python hosthatch_traffic.py --server SERVER_ID
    python hosthatch_traffic.py --server SERVER_ID --json

If more cookies are needed, set HOSTHATCH_COOKIE to the full Cookie header.
"""

from datetime import datetime, timedelta, timezone
import argparse
import json
import os
import re
import sys
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

urlopen = build_opener(NoRedirect).open


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def parse_traffic(html):
    """Extract the billing bandwidth summary, ignoring scripts and styles."""
    parser = PageText()
    parser.feed(html)
    text = re.sub(r"\s+", " ", " ".join(parser.parts))
    amount = r"(\d+(?:\.\d+)?\s*(?:[KMGTPE]i?B|B))"
    match = re.search(
        amount + r"\s+used\s+out\s+of\s+" + amount + r"\s+allocation\b",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        raise ValueError(
            "未找到流量数据：Cookie 可能已失效、遇到验证页，或页面结构已改变。"
        )
    return {"used": match.group(1).strip(), "total": match.group(2).strip()}


def get_traffic(server_id, cookie=None, timeout=30):
    """Return bandwidth and the next payment date for the same server."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", server_id):
        raise ValueError("服务器 ID 格式不正确。")
    cookie = cookie or os.environ.get("HOSTHATCH_COOKIE")
    if not cookie:
        session_id = os.environ.get("HOSTHATCH_SESSIONID", "").strip()
        if not session_id:
            raise ValueError("请先设置 HOSTHATCH_SESSIONID 或 HOSTHATCH_COOKIE 环境变量。")
        cookie = "sessionid=" + session_id
    request = Request(
        f"https://console.hosthatch.com/servers/{server_id}/",
        headers={"Cookie": cookie, "User-Agent": "Mozilla/5.0", "Accept": "text/html"},
    )
    with urlopen(request, timeout=timeout) as response:
        if "/login" in response.url or "/signin" in response.url:
            raise ValueError("登录已失效，请更新 Cookie。")
        html = response.read().decode(response.headers.get_content_charset() or "utf-8")
    values = parse_traffic(html)
    paths = set(re.findall(r"""axios\.get\(['"](/servers/\d+/billing/)['"]""", html))
    if len(paths) != 1:
        raise ValueError("无法确定当前服务器的账单地址")
    billing = Request("https://console.hosthatch.com" + paths.pop(),
                      headers={"Cookie": cookie, "User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urlopen(billing, timeout=timeout) as response:
        due = json.load(response)["nextduedate"]
    day = datetime.strptime(due.split()[0].split("T")[0], "%Y-%m-%d")
    end = day.replace(hour=23, minute=59, second=59, tzinfo=timezone(timedelta(hours=8)))
    return dict(values, due_date=day.date().isoformat(), expire=int(end.timestamp()))


def main():
    parser = argparse.ArgumentParser(description="获取 HostHatch 已用流量和总额度")
    parser.add_argument("--server", required=True, help="HostHatch 服务器 ID")
    parser.add_argument("--json", action="store_true", help="输出 JSON，方便其他程序调用")
    args = parser.parse_args()
    try:
        traffic = get_traffic(args.server)
    except HTTPError as exc:
        print(f"请求失败：HTTP {exc.code}，请检查 Cookie 和服务器 ID。", file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        print(f"获取失败：{exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(traffic, ensure_ascii=False))
    else:
        print(f"流量：已用 {traffic['used']} / 总额 {traffic['total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
