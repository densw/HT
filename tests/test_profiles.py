"""Regression coverage for upgrades, routing references and client isolation."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import yaml

from profiles import expand
from remote_server import PUBLIC4, PUBLIC6, TAIL4, TAIL6, client_type, subscription_body


class ProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (Path(__file__).resolve().parents[1] / 'templates/network.json').read_text(encoding='utf-8-sig')
        for key, ip in zip(('PUBLIC4', 'PUBLIC6', 'TAIL4', 'TAIL6'), (PUBLIC4, PUBLIC6, TAIL4, TAIL6)):
            source = source.replace('@' + key + '@', ip)
        cls.original = json.loads(source)['client']
        for node in cls.original['proxies']:
            if node['type'] == 'ssh':
                node['private-key'] = 'test-only-secret'
        cls.base = {'inventory': {'current': 'ht'}, 'subscriptions': {'ht': {
            'yaml': yaml.safe_dump(cls.original, allow_unicode=True), 'summary': {}}}}
        cls.extra = []
        for kind in ('anytls', 'tuic', 'vless', 'ss'):
            for network, addr in [('公网 IPv4', PUBLIC4), ('公网 IPv6', PUBLIC6),
                                  ('Tailscale IPv4', TAIL4), ('Tailscale IPv6', TAIL6)]:
                if kind == 'ss' and 'Tailscale' in network:
                    continue
                node = dict(type=kind, name=kind + ' ' + network, server=addr, password='fixture')
                if kind == 'vless':
                    node['encryption'] = 'fixture'
                cls.extra.append(node)
        cls.expanded = expand(cls.base, cls.extra)
        cls.source = cls.expanded['subscriptions']['ht']['yaml']

    def view(self, client):
        return yaml.safe_load(subscription_body(self.source, client))

    def test_upgrade(self):
        data = self.view('clash')
        self.assertEqual(self.expanded, expand(self.expanded, self.extra))
        self.assertEqual(self.original, self.view('legacy'))
        self.assertEqual(client_type({'client': ['legacy']}, 'Shadowrocket'), 'legacy')
        self.assertEqual(data, self.view('shadowrocket'))
        self.assertEqual(self.original['rules'], data['rules'])
        self.assertEqual(len(data['rules']), 695)
        self.assertEqual(data['proxies'][:8]+data['proxies'][-2:], self.original['proxies'])
        for i in (0,1):
            relay = data['proxies'][14+i]
            self.assertEqual(relay['server'], data['proxies'][12+i]['server'])
            self.assertEqual(relay['dialer-proxy'], data['proxies'][2+i]['name'])
        self.assertEqual(data['proxy-groups'][0]['proxies'][:24], [n['name'] for n in data['proxies']])
        self.assertTrue(all(set(n) == {'name', 'type'} for n in self.expanded['inventory']['nodes']))
        self.assertEqual(self.expanded['subscriptions']['ht']['summary']['group_count'], 14)
        self.assertEqual(len(yaml.safe_load(self.base['subscriptions']['ht']['yaml'])['proxies']), 10)

    def test_valid_groups(self):
        for mode, count, groups in [('clash', 24, 14), ('public', 12, 13), ('tail', 25, 14),
                                    ('legacy', 10, 5), ('ipv4', 2, 1)]:
            with self.subTest(mode=mode):
                cfg = self.view(mode)
                nodes = {n['name'] for n in cfg['proxies']}
                self.assertEqual(count, len(nodes))
                graph = {g['name']: g['proxies'] for g in cfg['proxy-groups']}
                self.assertEqual(groups, len(graph))

                def walk(name, seen):
                    if name not in nodes | {'DIRECT', 'REJECT'}:
                        self.assertNotIn(name, seen)
                        self.assertTrue(graph[name])
                        for target in graph[name]:
                            walk(target, seen | {name})
                for name in graph:
                    walk(name, set())

    def test_isolation(self):
        public = self.view('public')
        self.assertEqual(public['rules'], self.original['rules'])
        self.assertNotIn('test-only-secret', str(public))
        self.assertNotIn('Tailscale', str(public))
        self.assertTrue(all(p['server'] in (PUBLIC4, PUBLIC6) for p in public['proxies']))
        tail = self.view('tail')['proxies']
        self.assertEqual(sum(n.get('dialer-proxy') == 'Tailscale' for n in tail), 8)
        self.assertEqual(tail[6:8], self.original['proxies'][6:8])
        self.assertNotIn('auth-key', tail[-1])

    def test_reject_duplicates(self):
        invalid = deepcopy(self.extra)
        invalid[0]['name'] = invalid[1]['name']
        with self.assertRaises(ValueError):
            expand(self.base, invalid)
