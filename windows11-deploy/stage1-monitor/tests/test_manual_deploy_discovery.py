import unittest
import app

class ManualDeployDiscoveryTests(unittest.TestCase):
    def test_deploy_task_type_and_cancel(self):
        self.assertTrue(app.task_is_deploy({'taskTypeID':'1'}))
        self.assertFalse(app.task_is_deploy({'taskTypeID':'2'}))
        st=app.empty_state()
        dep=app.register_deployment(st,{'deployment_id':'D1','server':'A','host_id':'1','host_name':'PC01','mac':'00:11:22:33:44:55'})
        self.assertIsNotNone(app.deployment_for_identity(st,'A','1','PC01','','0011.2233.4455'))
        app.cancel_deployment(st,'D1','test')
        self.assertIsNone(app.deployment_for_identity(st,'A','1','PC01','','00-11-22-33-44-55'))
        self.assertTrue(dep['closed'])
