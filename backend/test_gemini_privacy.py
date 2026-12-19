import json, sys, unittest, tempfile
from pathlib import Path
from fastapi.testclient import TestClient

# ensure project root import
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unittest.mock import patch

import backend.main as main

SENTINELS = [
    'ORD-001','ORD-002','ORD-003',
    '2026-11-01','2026/11/01','2026-11-02','2026.11.03','2026-11-5',
    'Electronics','Clothing','Books','Baku','New York',
    'Laptop','Jacket','Keyboard','Monitor','Book',
    '4500','1200','300','45','34.5','49.99'
]

class PrivacyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("agent._env_gemini_key", return_value="offline-test-key-for-mock-only"))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main, "OUTPUT_DIR", root))
        self.client = TestClient(main.app)
        self.dataset = str((ROOT/'data/dirty_sales.csv').resolve())

    def test_headers_only_no_row_leak_and_no_tool_output_sent_back(self):
        calls=[]
        import httpx
        import agent
        fake_json = json.dumps({"steps": [{"action": "group_aggregate", "columns": ["category"], "agg": "count"}]})

        def respond(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 1, "model": "mock",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": fake_json},
                             "finish_reason": "stop"}],
            })

        with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
            sdk = agent.OpenAI
            with patch("agent.OpenAI", side_effect=lambda **kw: sdk(**{**kw, "http_client": transport})):
                request = {
                    "history": [{"role": "user", "content": "private-history"}],
                    "message": "total amount by category", "file_path": self.dataset, "provider_mode": "gemini",
                }
                preview = self.client.post("/api/chat/review", json=request).json()
                self.assertEqual(self.client.post("/api/chat", json=request).status_code, 409)
                self.assertFalse(calls)
                r = self.client.post("/api/chat", json={**request, "approval": preview["approval"]})
                self.assertEqual(preview["body"], calls[0])
        self.assertEqual(r.status_code,200, r.text)
        body=r.json()
        self.assertEqual(body['context_mode'],'headers_only')
        self.assertEqual(body['privacy_audit']['raw_rows_sent'],0)
        self.assertTrue(body['privacy_audit']['privacy_guard_passed'])
        sent=[c.lower() for c in body['privacy_audit']['column_names_sent']]
        # dirty_sales.csv actual columns
        for col in ['order_id','date','category','city','product','units_sold','revenue']:
            self.assertIn(col, sent)
        # only one outbound call
        self.assertEqual(len(calls),1)
        outbound = calls[0]['messages']
        blob=json.dumps(outbound, ensure_ascii=False)
        # headers present (actual dirty_sales.csv columns)
        for col in ['order_id','date','category','city','product','units_sold','revenue']:
            self.assertIn(col, blob.lower())
        # sentinel raw values absent
        leaked=[s for s in SENTINELS if s.lower() in blob.lower()]
        self.assertEqual(leaked, [], f'Leaked sentinels: {leaked}')
        # tool outputs not sent back (check user payload / captured messages content; system prompt may mention schema field names)
        user_blob=json.dumps([m for m in outbound if m.get('role')=='user'], ensure_ascii=False).lower()
        for marker in ['traceback','rows_before','rows_after','audit_log.csv','sample_rows','preview_rows','flagged_rows','local result']:
            self.assertNotIn(marker.lower(), user_blob)
        self.assertNotIn('tool_calls', user_blob)
        # exact outbound payload matches captured
        self.assertEqual(body['privacy_audit']['exact_outbound_payload'], calls[0])
        self.assertNotIn('private-history',blob)
        # The result must include a deterministic local execution audit.
        payload = body.get('payload') or {}
        self.assertEqual(payload.get('status'), 'success', str(payload)[:500])
        self.assertTrue(payload["audit"])

    def test_gemini_selector_routes_and_handles_plain_greeting(self):
        import httpx
        import agent
        calls = []
        options = []

        def respond(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 1, "model": "mock",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hello! I can help analyze this dataset."},
                             "finish_reason": "stop"}],
            })

        sdk = agent.OpenAI

        def factory(**kwargs):
            options.append(kwargs)
            return sdk(**{**kwargs, "http_client": httpx.Client(transport=httpx.MockTransport(respond))})

        with patch("agent.OpenAI", side_effect=factory):
            request = {"message": "hi", "file_path": self.dataset, "provider_mode": "gemini"}
            preview = self.client.post("/api/chat/review", json=request)
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertFalse(calls)
            body = preview.json()
            response = self.client.post("/api/chat", json={**request, "approval": body["approval"]})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["answer"], "Hello! I can help analyze this dataset.")
        self.assertEqual(result["provider_used"], "gemini")
        self.assertEqual(result["context_mode"], "headers_only")
        self.assertEqual(result["privacy_audit"]["exact_outbound_payload"], calls[0])
        self.assertEqual(options[0]["base_url"], agent.GEMINI_BASE_URL)
        self.assertEqual(options[0]["api_key"], "offline-test-key-for-mock-only")
        self.assertEqual(calls[0]["model"], body["body"]["model"])
        self.assertNotIn("ORD-001", json.dumps(calls[0]))

    def test_gemini_fenced_plan_is_accepted(self):
        import httpx
        import agent
        calls = []
        fake_plan = "```json\n" + json.dumps({"steps": [{"action": "group_aggregate", "agg": "count"}]}) + "\n```"

        def respond(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 1, "model": "mock",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": fake_plan},
                             "finish_reason": "stop"}],
            })

        sdk = agent.OpenAI
        with patch("agent.OpenAI", side_effect=lambda **kw: sdk(**{**kw, "http_client": httpx.Client(transport=httpx.MockTransport(respond))})):
            request = {"message": "count rows", "file_path": self.dataset, "provider_mode": "gemini"}
            preview = self.client.post("/api/chat/review", json=request).json()
            response = self.client.post("/api/chat", json={**request, "approval": preview["approval"]})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "success", result.get("answer"))
        self.assertEqual(result["payload"]["plan"]["steps"][0]["action"], "group_aggregate")
        self.assertEqual(len(calls), 1)

    def test_missing_gemini_key_is_rejected_before_review(self):
        with patch("agent._env_gemini_key", return_value=""), patch("agent.OpenAI") as provider:
            response = self.client.post("/api/chat/review", json={
                "message": "count rows", "file_path": self.dataset, "provider_mode": "gemini"})
            provider.assert_not_called()
        self.assertEqual(response.status_code, 400)
        self.assertIn("GEMINI_API_KEY", response.text)

    def test_invalid_provider_response(self):
        from types import SimpleNamespace
        request = {"message": "count", "file_path": self.dataset, "provider_mode": "gemini"}
        review = self.client.post("/api/chat/review", json=request).json()
        with patch("agent.OpenAI") as sdk:
            send = sdk.return_value.__enter__.return_value.chat.completions.create
            for content in ("not JSON", '{"steps":[{"action":"run_python_analysis"}]}',
                            '{"steps":[{"action":"filter_rows","column":"absent","value":5}]}'):
                send.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
                response = self.client.post("/api/chat", json={**request,"approval":review["approval"]}).json()
                self.assertEqual(response["status"], "error")
                self.assertEqual(response["privacy_audit"]["exact_outbound_payload"], review["body"])
                self.assertEqual(response["trace"], [])

    def test_reject_unknown_commands(self):
        from backend.plans import Plan, execute
        import pandas as pd
        for raw in ['bad', '{"steps":[{"action":"python"}]}', '{"steps":[{"action":"deduplicate","code":"anything"}]}']:
            with self.assertRaises(ValueError):
                Plan.model_validate_json(raw)
        with self.assertRaisesRegex(ValueError, "Unknown columns"):
            execute(pd.DataFrame({"x": [1]}), Plan.model_validate({"steps": [{"action":"deduplicate","columns":["y"]}]}))

    def test_approved_summary_rejects_without_consent_or_bad_hash_or_extra_item(self):
        p = self.client.post('/api/chat/summary-preview', json={'file_path':self.dataset,'user_question':'explain','max_items':6})
        self.assertEqual(p.status_code,200, p.text)
        prev=p.json()
        ids=[i['id'] for i in prev['candidate_items'] if i.get('included_by_default')]
        self.assertTrue(ids)
        # no consent
        r1 = self.client.post('/api/chat/explain-approved', json={'preview_id':prev['preview_id'],'preview_hash':prev['preview_hash'],'selected_item_ids':ids[:1],'user_question':'explain','file_path':self.dataset,'consent_approved':False,'provider_mode':'gemini'})
        self.assertIn(r1.status_code,(400,403))
        # bad hash
        r2 = self.client.post('/api/chat/explain-approved', json={'preview_id':prev['preview_id'],'preview_hash':'bad','selected_item_ids':ids[:1],'user_question':'explain','file_path':self.dataset,'consent_approved':True,'provider_mode':'gemini'})
        self.assertIn(r2.status_code,(400,403))
        # injected extra item
        r3 = self.client.post('/api/chat/explain-approved', json={'preview_id':prev['preview_id'],'preview_hash':prev['preview_hash'],'selected_item_ids':ids[:1]+['m999'],'user_question':'explain','file_path':self.dataset,'consent_approved':True,'provider_mode':'gemini'})
        self.assertIn(r3.status_code,(400,403))


    def test_approved_summary_stays_local(self):
        preview = self.client.post("/api/chat/summary-preview", json={"file_path": self.dataset}).json()
        with patch("agent.OpenAI") as provider:
            response = self.client.post("/api/chat/explain-approved", json={
                "file_path": self.dataset, "preview_id": preview["preview_id"],
                "preview_hash": preview["preview_hash"], "consent_approved": True,
                "selected_item_ids": [preview["candidate_items"][0]["id"]],
                "user_question": "Explain", "provider_mode": "gemini",
            })
            self.assertEqual(response.status_code, 403)
            provider.assert_not_called()

    def test_summary_preview_sanitizes_pii_and_singletons(self):
        # create synthetic csv
        synth = main.OUTPUT_DIR / "temp.csv"
        synth.write_text('customer_name,email,phone,category,amount\nAlice,alice@example.com,+994501112233,A,10\nBob,bob@example.com,+15550001111,B,20\n', encoding='utf-8')
        try:
            p = self.client.post('/api/chat/summary-preview', json={'file_path':str(synth),'user_question':'summary','max_items':10})
            self.assertEqual(p.status_code,200, p.text)
            prev=p.json()
            blob=json.dumps(prev, ensure_ascii=False).lower()
            for bad in ['alice@example.com','bob@example.com','+994501112233','+15550001111','alice','bob']:
                self.assertNotIn(bad.lower(), blob)
            reasons=[str(x.get('reason')).lower() for x in prev.get('filtered_out_items',[])]
            self.assertTrue(any('sensitive' in r or 'pii' in r or 'singleton' in r for r in reasons), reasons)
            cand_blob=json.dumps(prev.get('candidate_items',[]), ensure_ascii=False).lower()
            self.assertNotIn('alice', cand_blob)
            self.assertNotIn('bob', cand_blob)
        finally:
            if synth.exists(): synth.unlink()

if __name__ == '__main__':
    unittest.main(verbosity=2)
