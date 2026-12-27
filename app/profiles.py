"""Build a full Hosthatch profile and derive safe per-client views."""
from collections import Counter
from copy import deepcopy

import yaml


def _old(node):
    return node['type'] in ('ssh', 'hysteria2') or (
        node['type'] == 'vless' and not node.get('encryption') and 'VLESS PQ' not in node['name'])


def _tail(node):
    return 'Tailscale' in node['name'] or bool(node.get('dialer-proxy'))


def _strategies(nodes):
    # Each group contains only actual nodes. No group can recurse into Proxy.
    def group(name, candidates, latency=False):
        result = dict(name=name, type='url-test' if latency else 'fallback',
                      proxies=[n['name'] for n in candidates],
                      url='https://www.gstatic.com/generate_204', interval=300,
                      timeout=5000, lazy=True)
        if latency:
            result['tolerance'] = 15
        return result

    def prefer(*order):
        # Try IPv4 before IPv6 within each priority class. Sorting is stable.
        def priority(n):
            kind = 'pq' if n['type'] == 'vless' and not _old(n) else n['type']
            return order.index(kind) if kind in order else len(order), 'IPv6' in n['name']
        return sorted(nodes, key=priority)

    return [
        group('🟢 智能连接', prefer('vless', 'anytls', 'hysteria2', 'ss', 'tuic', 'pq', 'ssh')),
        group('⚡ 最低延迟', nodes, latency=True),
        # HTTP health probes test availability, not bulk bandwidth.
        group('📥 高速下载', prefer('hysteria2', 'tuic', 'vless', 'anytls', 'ss', 'pq', 'ssh')),
        group('🛡️ 稳定优先', prefer('vless', 'anytls', 'ss', 'pq', 'ssh')),
        group('🌐 公网自动', (n for n in nodes if not _tail(n)), latency=True),
        group('🔗 Tail 自动', (n for n in nodes if _tail(n)), latency=True),
        group('🆘 应急连接', (n for n in prefer('ss', 'anytls', 'vless', 'ssh')
                            if n['type'] in ('ss', 'anytls', 'ssh') or n.get('reality-opts'))),
        group('🔒 安全模式', [n for n in prefer('pq', 'vless') if n['type'] == 'vless']),
        group('🎮 游戏模式', (n for n in prefer('tuic', 'hysteria2', 'ss', 'vless')
                            if n['type'] != 'ssh' and n.get('udp', True))),
    ]


def _dump(config):
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False, width=4096)


def _filter(config, retained):
    """Drop references to removed nodes and any group that becomes empty."""
    if not retained:
        raise ValueError('No compatible nodes')
    removed = {n['name'] for n in config['proxies']} - {n['name'] for n in retained}
    config['proxies'] = retained
    while removed:
        empty = set()
        for group in config['proxy-groups']:
            group['proxies'] = [name for name in group['proxies'] if name not in removed]
            if not group['proxies']:
                empty.add(group['name'])
        config['proxy-groups'] = [g for g in config['proxy-groups'] if g['name'] not in empty]
        removed = empty
    return config


def _legacy(config):
    strategy_names = {s['name'] for s in _strategies([])}
    config['proxy-groups'] = [g for g in config['proxy-groups'] if g['name'] not in strategy_names]
    for group in config['proxy-groups']:
        group['proxies'] = [name for name in group['proxies'] if name not in strategy_names]
    return _filter(config, [n for n in config['proxies'] if _old(n)])


def expand(data, extra_nodes):
    """Preserve base credentials, routing and default selection across repeat upgrades."""
    result = deepcopy(data)
    inventory = result['inventory']
    profile = result['subscriptions'][inventory['current']]
    config = _legacy(yaml.safe_load(profile['yaml']))
    base = config['proxies']
    if len(base) != 10 or len(extra_nodes) != 14 or any(_old(n) for n in extra_nodes):
        raise ValueError('Expected ten original nodes and fourteen additions')
    nodes = ([n for n in base if n['type'] != 'ssh'] + [deepcopy(n) for n in extra_nodes]
             + [n for n in base if n['type'] == 'ssh'])
    # QUIC over a 1280-byte tail interface can stall during handshake.
    # Use the matching Tail REALITY first hop just like the original HY2 pair.
    for node in nodes:
        if node['type'] == 'tuic' and _tail(node):
            first = next(n for n in base if n['type'] == 'vless' and n['server'] == node['server'])
            target = next(n for n in nodes if n['type'] == 'tuic' and not _tail(n)
                          and (':' in n['server']) == (':' in node['server']))
            node['server'] = target['server']
            node['dialer-proxy'] = first['name']
            node['name'] += ' · REALITY 中转'
    names = [n['name'] for n in nodes]
    if len(set(names)) != len(names):
        raise ValueError('Duplicate node name')
    config['proxies'] = nodes
    groups = config['proxy-groups']
    strategies = _strategies(nodes)
    old_names = {n['name'] for n in base}
    for group in groups:
        choices = group['proxies']
        if old_names.issubset(choices):
            group['proxies'] = names + [name for name in choices if name not in old_names]
            group['proxies'].extend(s['name'] for s in strategies)
    groups.extend(strategies)
    profile['yaml'] = _dump(config)
    profile['summary'].update(proxy_node_count=len(nodes), config_entry_count=len(nodes),
                              group_count=len(groups), protocol_counts=dict(Counter(n['type'] for n in nodes)))
    inventory['nodes'] = [dict(name=n['name'], type=n['type']) for n in nodes]
    inventory['groups'] = groups
    return result


def public_only(data, public):
    """Remove dormant private listeners and update the dashboard to match the subscription."""
    inventory = data['inventory']
    profile = data['subscriptions'][inventory['current']]
    profile['yaml'] = render(profile['yaml'], 'public', public, ())
    config = yaml.safe_load(profile['yaml'])
    nodes, groups = config['proxies'], config['proxy-groups']
    inventory['nodes'] = [dict(name=n['name'], type=n['type']) for n in nodes]
    inventory['groups'] = groups
    profile['summary'].update(proxy_node_count=len(nodes), config_entry_count=len(nodes),
                              group_count=len(groups), protocol_counts=dict(Counter(n['type'] for n in nodes)))
    return data


def render(source, client, public, tail):
    if client not in ('public', 'legacy', 'tail', 'ipv4'):
        return source
    config = yaml.safe_load(source)
    if client == 'legacy':
        return _dump(_legacy(config))
    if client == 'tail':
        for node in config['proxies']:
            # Preserve Hysteria2 -> REALITY. Its REALITY first hop now uses tsnet.
            if node['server'] in tail and not node.get('dialer-proxy'):
                node['dialer-proxy'] = 'Tailscale'
        config['proxies'].append({'name': 'Tailscale', 'type': 'tailscale', 'udp': True,
                                  'accept-routes': False, 'state-dir': 'ht-tailscale'})
        config['log-level'] = 'info'
        return _dump(config)
    nodes = [n for n in config['proxies'] if n['server'] in public and not _tail(n)
             and n['type'] in ('vless', 'hysteria2', 'anytls', 'tuic', 'ss')]
    if client == 'public':
        return _dump(_filter(config, nodes))
    # Keep the emergency IPv4 profile parseable by older clients.
    rescue = [n for n in nodes if n['server'] == public[0] and _old(n)]
    if not rescue:
        raise ValueError('Public IPv4 profile unavailable')
    return _dump({'proxies': rescue, 'proxy-groups': [
        {'name': 'Proxy', 'type': 'select', 'proxies': [n['name'] for n in rescue]}],
        'rules': ['MATCH,Proxy']})
