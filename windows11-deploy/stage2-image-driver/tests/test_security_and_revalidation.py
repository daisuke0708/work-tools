import os, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class SecurityRevalidationTests(unittest.TestCase):
    def setUp(self):
        os.environ['DRY_RUN']='true'
        os.environ['DEPLOY_GROUP']='osdeploy-deployers'
        os.environ.pop('CONFIRMATION_SECRET',None)
    def token(self,mapping='old',items=None):
        now=datetime.now(timezone.utc)
        payload={'case':'標準','mapping_hash':mapping,'operator':'alice','issued_at':now.isoformat(),'expires_at':(now+timedelta(minutes=5)).isoformat(),'nonce':'n','items':items or [{'server':'A','host_id':'1','host_name':'PC01','image_id':'10','image_name':'IMG'}]}
        return app.sign_payload(payload)
    def test_mapping_change_blocks_deploy(self):
        data={'case':'標準','checked':True,'confirm':'DEPLOY','confirmation_token':self.token('old'),'items':[{'server':'A','host_id':'1'}]}
        with patch.object(app,'mapping_hash',return_value='new'):
            code,obj=app.deploy_request(data,'alice')
        self.assertEqual(code,409);self.assertIn('対応表CSV',obj['error'])
    def test_selected_host_change_blocks_deploy(self):
        data={'case':'標準','checked':True,'confirm':'DEPLOY','confirmation_token':self.token('same'),'items':[{'server':'A','host_id':'2'}]}
        with patch.object(app,'mapping_hash',return_value='same'):
            code,obj=app.deploy_request(data,'alice')
        self.assertEqual(code,409);self.assertIn('選択Host',obj['error'])
    def test_deploy_group_required(self):
        headers={'X-Remote-User':'alice','X-Remote-Groups':'users'}
        with self.assertRaises(PermissionError): app.require_deploy_role(headers)
        self.assertEqual(app.require_deploy_role({'X-Remote-User':'alice','X-Remote-Groups':'users,osdeploy-deployers'}),'alice')
    def test_driver_api_token(self):
        os.environ['DRIVER_API_TOKEN']='secret'
        self.assertTrue(app.driver_token_ok({'X-Driver-Token':'secret'}))
        self.assertFalse(app.driver_token_ok({'X-Driver-Token':'wrong'}))

if __name__=='__main__': unittest.main()
