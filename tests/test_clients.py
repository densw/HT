import unittest
import yaml
from remote_server import client_type,subscription_body,PUBLIC4

class ClientTests(unittest.TestCase):
    def test_selection(self):
        for ua in ('','Clash Verge','Mihomo/1','ClashMeta/1','iPhone','Mozilla/5.0'):
            self.assertEqual(client_type({},ua),'clash')
        for ua in ('Shadowrocket/2.2.92 CFNetwork','shadowrocket','SHADOWROCKET/3000'):
            self.assertEqual(client_type({},ua),'shadowrocket')
            self.assertEqual(client_type({'client':['clash']},ua),'clash')
        self.assertEqual(client_type({'client':['shadowrocket']},''),'shadowrocket')

    def test_routing(self):
        source = '# keep\nrules:\n- MATCH,Others\n- IP-CIDR,100.64.0.0/10,DIRECT\n- IP-CIDR6,fd7a:115c:a1e0::/48,DIRECT,no-resolve\n'
        self.assertEqual(subscription_body(source,'clash'),source)
        self.assertEqual(subscription_body(source,'shadowrocket'),source)

    def test_ipv4_is_opt_in(self):
        self.assertEqual(client_type({'client':['ipv4']},'Shadowrocket'),'ipv4')
        source = yaml.safe_dump({'proxies':[
            dict(name='main',type='vless',server=PUBLIC4),
            dict(name='ssh',type='ssh',server='100.64.0.1'),
            {'name':'relay','type':'hysteria2','server':PUBLIC4,'dialer-proxy':'main'}]})
        result = yaml.safe_load(subscription_body(source,'ipv4'))
        self.assertEqual([p['name'] for p in result['proxies']],['main'])
        self.assertEqual(result['proxy-groups'][0]['proxies'],['main'])
        self.assertEqual(result['rules'],['MATCH,Proxy'])
