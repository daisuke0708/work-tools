import unittest
from pathlib import Path

class PublishCompatibilityTests(unittest.TestCase):
    def test_stage2_required_columns_are_published(self):
        text=Path(__file__).resolve().parents[1].joinpath('app.py').read_text(encoding='utf-8')
        block=text[text.index('def publish_mapping'):text.index('def update(')]
        for col in ['案件','メーカー','機種名','FOG Image名','ServerA Image ID','ServerB Image ID','有効/無効']:
            self.assertIn(repr(col), block)
        for old in ["'型番','Image名'","'Server A Image ID'","'Server B Image ID'"]:
            self.assertNotIn("fields=["+old, block)
