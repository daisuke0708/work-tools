import unittest
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class FakeClient:
    def __init__(self, host): self.host=host
    def get_hosts(self): return [self.host]
    def get_active_tasks(self): return []
    def get_multicast_sessions(self): return []
    def get_inventories(self):
        return [{'hostID':self.host['id'],'sysman':self.host['maker'],'sysproduct':self.host['model'],'sysserial':self.host['serial']}]
    def get_images(self): return [{'id':self.host['imageID'],'name':self.host['imageName']}]

class ABIntegrationTests(unittest.TestCase):
    def test_a_and_b_results_are_collected_in_one_view(self):
        state=app.empty_state()
        a=app.register_deployment(state,{'deployment_id':'DEP-A','server':'A','host_id':'1','host_name':'PC01','serial':'SA','mac':'00-11-22-33-44-01','image_id':'10','image_name':'IMG-A'})
        b=app.register_deployment(state,{'deployment_id':'DEP-B','server':'B','host_id':'2','host_name':'PC11','serial':'SB','mac':'00:11:22:33:44:11','image_id':'20','image_name':'IMG-B'})
        app.append_check(state,a,{'check_id':'A1','pnp':'OK','result':'SUCCESS'},'windows')
        app.append_check(state,b,{'check_id':'B1','pnp':'OK','result':'SUCCESS'},'windows')
        clients={
            'A':FakeClient({'id':'1','name':'PC01','maker':'HP','model':'G9','serial':'SA','primac':'001122334401','imageID':'10','imageName':'IMG-A'}),
            'B':FakeClient({'id':'2','name':'PC11','maker':'NEC','model':'M1','serial':'SB','primac':'00-11-22-33-44-11','imageID':'20','imageName':'IMG-B'}),
        }
        with patch.object(app,'load_state',return_value=state), patch.object(app,'build_clients',return_value=clients), patch.object(app,'target_names',return_value=['PC01','PC11']):
            rows,errors=app.collect()
        self.assertFalse(errors)
        self.assertEqual({r['server'] for r in rows},{'A','B'})
        self.assertTrue(all(r['result']=='SUCCESS' for r in rows))
        self.assertEqual({r['deployment_id'] for r in rows},{'DEP-A','DEP-B'})


    def test_single_configured_cell_is_not_an_error(self):
        state=app.empty_state()
        client=FakeClient({'id':'1','name':'PC01','maker':'HP','model':'G9','serial':'SA','primac':'00-11-22-33-44-01','imageID':'10','imageName':'IMG-A'})
        with patch.object(app,'load_state',return_value=state), patch.object(app,'build_clients',return_value={'A':client}), patch.object(app,'target_names',return_value=['PC01']):
            rows,errors=app.collect()
        self.assertFalse(errors)
        self.assertEqual([r['server'] for r in rows],['A'])

    def test_local_poc_config_and_first_install_gate(self):
        root=Path(__file__).resolve().parents[1]
        env_text=(root/'monitor.env.example').read_text(encoding='utf-8')
        install_text=(root/'install.sh').read_text(encoding='utf-8')
        self.assertIn('WEB_BIND=192.168.10.1',env_text)
        self.assertNotIn('WEB_BIND=127.0.0.1',env_text)
        self.assertIn('ALLOW_WILDCARD_BIND_WITH_FIREWALL=false',env_text)
        self.assertIn('systemctl disable --now osdeploy-monitor',install_text)
        self.assertIn('app.py --check-config',install_text)
        self.assertIn('サービスは disabled/stopped のままです',install_text)

if __name__=='__main__': unittest.main()
