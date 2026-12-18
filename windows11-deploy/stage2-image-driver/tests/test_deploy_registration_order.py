import unittest
from pathlib import Path

class DeployRegistrationOrderTests(unittest.TestCase):
    def test_monitor_registration_precedes_fog_writes_and_cancel_exists(self):
        text=Path(__file__).resolve().parents[1].joinpath('app.py').read_text(encoding='utf-8')
        block=text[text.index('def deploy_request'):text.index('def json_body')]
        self.assertLess(block.index('notify_deploy_start('), block.index('c.assign_image('))
        self.assertIn('cancel_deploy_start(', block)
        self.assertIn("'/api/deploy-cancel'", text)
