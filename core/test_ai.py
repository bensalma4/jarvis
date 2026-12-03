import unittest, tempfile, sqlite3, json, threading
from unittest.mock import patch
from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing
import ai_engine as e
from jarvis import Store

class TestAI(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'memory.sqlite3'; self.s=Store(self.path); e.schema(self.s.db); self.cfg=e.defaults(); self.p=self.cfg['profiles'][1]
    def tearDown(self): self.s.db.close(); self.tmp.cleanup()
    def test_defaults_and_routing(self):
        self.assertFalse(self.cfg['consent']); self.assertFalse(self.cfg['auto']); self.assertFalse(any(p['enabled'] for p in self.cfg['profiles']))
        self.assertEqual(e.route(self.cfg['profiles'],'auto')[0]['name'],'Claude Haiku'); self.assertEqual(e.route(self.cfg['profiles'],'manual')[0]['name'],'OpenAI Mini')
        self.assertEqual(e.validate(self.cfg),self.cfg)
    def test_summary_and_existing_data(self):
        dt=datetime.now(timezone.utc); self.s.activation(dt,'editor.exe'); self.s.add_usage(dt,'editor.exe',300); self.s.add_usage(dt,'private.exe',600); self.s.save_task('TOP SECRET TASK',None)
        self.s.put('enabled','1'); e.schema(self.s.db)
        p=e.context(self.s.db,{'private.exe'},{'routines':[('private.exe',1,2,False)],'sequences':[],'lapses':[]},'Hebrew'); self.assertIn('editor.exe',p); self.assertNotIn('private.exe',p); self.assertNotIn('TOP SECRET',p); self.assertEqual(self.s.last_app(),'editor.exe'); self.assertEqual(self.s.get('enabled'),'1')
    def test_call_and_feedback(self):
        with patch.object(e,'invoke',return_value=('```json\n{"summary":"Possible workflow","suggestion":"Try a template","evidence":"Repeated app usage"}\n```',100,200)):
            note=e.run_call(self.s.db,self.p,self.cfg,'fake','{}')
        self.assertEqual(note[1],'Possible workflow'); self.assertAlmostEqual(e.spend(self.s.db)[0],.000975)
        self.s.db.execute('UPDATE ai_notes SET rating=1 WHERE id=?',(note[0],)); self.s.db.commit()
        p=json.loads(e.context(self.s.db,set(),{'routines':[],'sequences':[],'lapses':[]},'Hebrew')); self.assertEqual(p['previous_ai_insights_unverified'][0]['rating'],1)
    def test_budget_and_daily_limit(self):
        self.cfg['budget']=0
        with self.assertRaises(e.BudgetError): e.reserve(self.s.db,self.p,self.cfg,'{}')
        self.cfg['budget']=5; self.cfg['daily']=1; e.reserve(self.s.db,self.p,self.cfg,'{}')
        with self.assertRaises(e.BudgetError): e.reserve(self.s.db,self.p,self.cfg,'{}')
    def test_parallel_budget(self):
        self.cfg['daily']=1; out=[]; barrier=threading.Barrier(2)
        def work():
            with closing(sqlite3.connect(self.path,timeout=10)) as db:
                barrier.wait()
                try: e.reserve(db,self.p,self.cfg,'{}'); out.append('ok')
                except e.BudgetError: out.append('blocked')
        ts=[threading.Thread(target=work) for _ in range(2)]
        for t in ts:t.start()
        for t in ts:t.join()
        self.assertCountEqual(out,['ok','blocked']); self.assertEqual(e.spend(self.s.db)[1],1)
    def test_uncertain_bill_retained(self):
        with patch.object(e,'invoke',side_effect=e.AIError('timeout')):
            with self.assertRaises(e.AIError):e.run_call(self.s.db,self.p,self.cfg,'fake','{}')
        self.assertGreater(e.spend(self.s.db)[0],0); self.assertEqual(self.s.db.execute('SELECT status FROM ai_calls').fetchone()[0],'uncertain')
    def test_adapters(self):
        samples=[({'content':[{'type':'text','text':'ok'}],'usage':{'input_tokens':1,'output_tokens':2}},0),({'choices':[{'message':{'content':'ok'}}],'usage':{'prompt_tokens':1,'completion_tokens':2}},1),({'candidates':[{'content':{'parts':[{'text':'ok'}]}}],'usageMetadata':{'promptTokenCount':1,'candidatesTokenCount':1,'thoughtsTokenCount':1}},2),({'message':{'content':'ok'},'prompt_eval_count':1,'eval_count':2},4)]
        for response,index in samples:
            with patch.object(e,'request_json',return_value=response) as req:
                self.assertEqual(e.invoke(self.cfg['profiles'][index],'dummy','{}'),('ok',1,2))
                self.assertNotIn('dummy',req.call_args.args[0])
    def test_cancel(self):
        with patch.object(e,'invoke') as req:
            with self.assertRaises(e.AIError):e.run_call(self.s.db,self.p,self.cfg,'fake','{}',cancelled=lambda:True)
            req.assert_not_called()
        self.assertEqual(e.spend(self.s.db)[1],0)
    def test_anthropic_body_claude5(self):
        b=e.anthropic_body('claude-haiku-5-5','sys',[{'role':'user','content':'x'}])
        self.assertEqual(b['output_config'],{'effort':'low'}); self.assertEqual(b['thinking'],{'type':'disabled'}); self.assertEqual(b['max_tokens'],e.MAX_OUT)
        b=e.anthropic_body('claude-sonnet-5-5','sys',[])
        self.assertEqual(b['output_config'],{'effort':'low'}); self.assertNotIn('thinking',b)
    def test_http_error_text(self):
        import io, urllib.error
        body=b'{"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low. sk-ant-abcdefghijkl"}}'
        err=urllib.error.HTTPError('u',400,'Bad',{},io.BytesIO(body))
        t=e.http_error_text(err); self.assertIn('400',t); self.assertIn('credit balance is too low',t); self.assertNotIn('abcdefghijkl',t)
        self.assertIn('invalid API key',e.http_error_text(urllib.error.HTTPError('u',401,'x',{},io.BytesIO(b'not json'))))
    def test_migrate_haiku_rates(self):
        cfg=e.defaults(); cfg['profiles'][0].update(rate_in=1.0,rate_out=5.0)
        self.assertTrue(e.migrate(cfg)); self.assertEqual((cfg['profiles'][0]['rate_in'],cfg['profiles'][0]['rate_out']),(.10,.50)); self.assertFalse(e.migrate(cfg))
if __name__=='__main__':unittest.main()
