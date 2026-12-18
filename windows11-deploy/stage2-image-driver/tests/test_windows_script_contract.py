import unittest
from pathlib import Path
class WindowsScriptContract(unittest.TestCase):
    def setUp(self):
        self.root=Path(__file__).resolve().parents[1]
        self.ps=(self.root/'postdeploy_driver_remediation.ps1').read_text(encoding='utf-8')
    def test_case_and_image_are_revalidated(self):
        self.assertIn("[string]$plan.case -ne $case",self.ps)
        self.assertIn("[string]$plan.image_name -ne [string]$dep.image_name",self.ps)
    def test_reboot_3010_has_bounded_state(self):
        self.assertIn('$LASTEXITCODE -eq 3010',self.ps)
        self.assertIn('max_auto_reboots',self.ps)
        self.assertIn('REBOOT_REQUIRED',self.ps)
        self.assertIn("deployment_id=$deploymentId;count=$count",self.ps)
    def test_driver_api_token_header_is_used(self):
        self.assertIn("X-Driver-Token",self.ps)
        self.assertIn('-Headers $driverHeaders',self.ps)

    def test_cell_b_defaults_to_cell_b_local_services(self):
        install=(self.root/'install_driver_remediation_task.ps1').read_text(encoding='utf-8')
        config=(self.root/'driver_remediation_config.example.json').read_text(encoding='utf-8')
        env=(self.root/'osdeploy.env.example').read_text(encoding='utf-8')
        self.assertIn("ServerBStage2Url='http://192.168.20.1:8081'",install)
        self.assertIn("ServerBMonitorUrl='http://192.168.20.1:8080'",install)
        self.assertIn('"stage2_url": "http://192.168.20.1:8081"',config)
        self.assertIn('"monitor_url": "http://192.168.20.1:8080"',config)
        self.assertIn('MONITOR_B_URL=http://192.168.20.1:8080',env)

    def test_local_cell_env_is_reachable_and_unconfigured_peer_is_disabled(self):
        env=(self.root/'osdeploy.env.example').read_text(encoding='utf-8')
        app=(self.root/'app.py').read_text(encoding='utf-8')
        self.assertIn('WEB_BIND=192.168.10.1',env)
        self.assertNotIn('WEB_BIND=127.0.0.1',env)
        self.assertIn('FOG_B_API_TOKEN=\n',env)
        self.assertIn('FOG_B_USER_TOKEN=\n',env)
        self.assertNotIn("errors.append(f'Server {server}: API設定なし')",app)

if __name__=='__main__': unittest.main()
