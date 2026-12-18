import importlib.util, os, pathlib, sys, unittest
from unittest.mock import patch
BASE=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
spec=importlib.util.spec_from_file_location('stage1_audit2',BASE/'app.py'); app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)

class Audit2Stage1(unittest.TestCase):
    def test_task_type_8_is_deploy(self):
        self.assertTrue(app.task_is_deploy({'taskTypeID':'8'})); self.assertFalse(app.task_is_deploy({'taskTypeID':'2'}))
    def test_new_task_does_not_match_old_task(self):
        dep={'fog_task_id':'10','fog_task_started_at':'2026-09-15T01:00:00+00:00','checks':[{'result':'SUCCESS'}]}
        self.assertFalse(app.task_matches_deployment(dep,{'id':'11','taskTypeID':'1','startTime':'2026-09-15T02:00:00+00:00'}))
    def test_unbound_checked_deployment_is_not_rebound(self):
        dep={'deploy_started_at':'2026-09-15T01:00:00+00:00','checks':[{'result':'SUCCESS'}]}
        self.assertFalse(app.task_matches_deployment(dep,{'id':'11','startTime':'2026-09-15T01:00:10+00:00'}))
    def test_identity_conflict_rejects_serial_and_mac(self):
        dep={'server':'A','host_id':'1','host_name':'PC01','serial':'AAA','mac':'001122334455'}
        self.assertIn('serial',app.identity_conflicts(dep,'A','1','PC01','BBB','00-11-22-33-44-55'))
        self.assertIn('mac',app.identity_conflicts(dep,'A','1','PC01','AAA','00-11-22-33-44-66'))
    def test_deployment_lookup_rejects_conflicting_identity(self):
        state=app.empty_state();d=app.register_deployment(state,{'server':'A','host_id':'1','host_name':'PC01','serial':'AAA','mac':'00:11:22:33:44:55'})
        self.assertIsNone(app.deployment_for_identity(state,'A','1','PC01','BBB','00:11:22:33:44:55'))
        self.assertEqual(d['deployment_id'],app.deployment_for_identity(state,'A','1','PC01','AAA','00-11-22-33-44-55')['deployment_id'])
    def _valid_env(self):
        return {
            'FOG_A_URL':'http://192.168.10.1/fog','FOG_A_API_TOKEN':'api-real','FOG_A_USER_TOKEN':'user-real',
            'FOG_B_URL':'http://192.168.20.1/fog','FOG_B_API_TOKEN':'','FOG_B_USER_TOKEN':'',
            'POSTCHECK_TOKEN':'post-real','MONITOR_HOSTS':'PC01,PC02','WEB_BIND':'192.168.10.1',
            'ALLOW_WILDCARD_BIND_WITH_FIREWALL':'false',
        }
    def test_runtime_config_rejects_placeholder_token(self):
        e=self._valid_env();e['POSTCHECK_TOKEN']='CHANGE_ME'
        with patch.dict(os.environ,e,clear=True): self.assertTrue(app.runtime_config_errors())
    def test_runtime_config_accepts_single_cell(self):
        with patch.dict(os.environ,self._valid_env(),clear=True): self.assertEqual([],app.runtime_config_errors())
    def test_runtime_config_rejects_wildcard_without_firewall_confirmation(self):
        e=self._valid_env();e['WEB_BIND']='0.0.0.0'
        with patch.dict(os.environ,e,clear=True): self.assertTrue(any('Firewall' in x for x in app.runtime_config_errors()))
    def test_runtime_config_accepts_wildcard_after_firewall_confirmation(self):
        e=self._valid_env();e['WEB_BIND']='0.0.0.0';e['ALLOW_WILDCARD_BIND_WITH_FIREWALL']='true'
        with patch.dict(os.environ,e,clear=True): self.assertEqual([],app.runtime_config_errors())
if __name__=='__main__':unittest.main()
