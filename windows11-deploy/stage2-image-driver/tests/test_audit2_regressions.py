import importlib.util, pathlib, sys, tempfile, unittest, os
BASE=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
spec=importlib.util.spec_from_file_location('stage2_audit2',BASE/'app.py'); app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)

class Audit2Stage2(unittest.TestCase):
    def setUp(self):
        os.environ['DRY_RUN']='true'
    def test_mac_normalization(self):
        self.assertEqual(app.normalize_mac('00-11:22.33-44:55'),'001122334455')
    def test_driver_package_hash_changes_with_content(self):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td);(p/'a.inf').write_text('a');h1=app.driver_package_hash(p);(p/'a.inf').write_text('b');h2=app.driver_package_hash(p);self.assertNotEqual(h1,h2)
    def test_driver_package_token_binds_mapping_and_package(self):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td);(p/'a.inf').write_text('x')
            plan={'case':'C','manufacturer':'M','model':'X','image_name':'IMG','driver_folder':'D','mapping_hash':'abc'}
            tok=app.make_driver_package_token(plan,p);self.assertEqual('driver-package',app.verify_driver_package_token(tok,plan,p)['kind'])
    def test_driver_package_token_rejects_changed_package(self):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td);f=p/'a.inf';f.write_text('x');plan={'case':'C','manufacturer':'M','model':'X','image_name':'IMG','driver_folder':'D','mapping_hash':'abc'};tok=app.make_driver_package_token(plan,p);f.write_text('changed')
            with self.assertRaises(RuntimeError):app.verify_driver_package_token(tok,plan,p)
    def test_powershell_uses_package_token_and_pending_result(self):
        text=(BASE/'postdeploy_driver_remediation.ps1').read_text(encoding='utf-8')
        self.assertIn('package_token',text);self.assertIn('pending_result_',text);self.assertIn('Save-Pending',text)
if __name__=='__main__':unittest.main()
