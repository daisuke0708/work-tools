import ast,unittest
from pathlib import Path
class DryRunStaticContract(unittest.TestCase):
 def test_write_calls_not_in_capture_plan(self):
  src=(Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8')
  tree=ast.parse(src);fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='capture_plan');segment=ast.get_source_segment(src,fn)
  for word in ['create_image(','assign_image(','create_capture_task(','rsync_run(','publish_mapping(']:self.assertNotIn(word,segment)
 def test_dry_run_precedes_execution(self):
  src=(Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8');dry=src.index("if benv('DRY_RUN',True):audit({'event':'CAPTURE_PLAN'"); execute=src.index('execute_capture_plan(plan)',dry); self.assertLess(dry,execute)
 def test_dry_run_blocks_manual_replication_and_final_transitions(self):
  src=(Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8')
  for endpoint in ["if p=='/api/replicate/complete':","if p=='/api/b-verify':","if p=='/api/complete':"]:
   pos=src.index(endpoint); segment=src[pos:pos+500]; self.assertIn("if benv('DRY_RUN',True)",segment)
 def test_sync_button_requires_live_and_exact_sync(self):
  html=(Path(__file__).resolve().parents[1]/'templates/index.html').read_text(encoding='utf-8')
  self.assertIn('id="syncBtn" disabled',html);self.assertIn("val('sync')!=='SYNC'",html);self.assertIn('lastStatus.dry_run',html)
if __name__=='__main__':unittest.main()
