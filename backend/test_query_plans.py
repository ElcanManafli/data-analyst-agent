import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pandas as pd
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import agent
import backend.main as main
from backend.plans import (
    Plan,
    _parse_plan,
    execute,
    is_schema_question,
    metadata_answer,
    response_plain_text,
    try_parse_plan,
)


def sample_frame():
    return pd.DataFrame({
        "order_id": ["A1", "A2", "A3", "A4", "A5", "A6"],
        "category": ["Books", " Electronics ", "Books", "Electronics", "Clothing", "Books"],
        "revenue": ["$1,200.50", "N/A", "  ", "$900", "$1,200.50", None],
        "date": ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-05", "2026-11-06", "2026-11-07"],
        "note": ["ok", "missing", " - ", "NA", "null", "ok"],
    })


class QueryPlanTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("agent._env_gemini_key", return_value="offline-test-key-for-mock-only"))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main, "OUTPUT_DIR", root))
        self.dataset = root / "query-test.csv"
        sample_frame().to_csv(self.dataset, index=False)
        self.client = TestClient(main.app)

    def run_plan(self, raw):
        frame = sample_frame()
        result, trace = execute(frame, Plan.model_validate(raw))
        return result, trace

    def ask(self, message, content):
        calls = []

        def respond(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 1, "model": "mock",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                             "finish_reason": "stop"}],
            })

        sdk = agent.OpenAI
        transport = httpx.Client(transport=httpx.MockTransport(respond))
        request = {"message": message, "file_path": str(self.dataset), "provider_mode": "gemini"}
        with transport, patch("agent.OpenAI", side_effect=lambda **kw: sdk(**{**kw, "http_client": transport})):
            preview = self.client.post("/api/chat/review", json=request)
            self.assertEqual(preview.status_code, 200, preview.text)
            response = self.client.post("/api/chat", json={**request, "approval": preview.json()["approval"]})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["context_mode"], "headers_only")
        self.assertEqual(result["privacy_audit"]["raw_rows_sent"], 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["privacy_audit"]["exact_outbound_payload"], calls[0])
        self.assertEqual(preview.json()["body"], calls[0])
        return result, calls, preview.json()

    def test_greeting_is_separate_from_data_plans(self):
        result, calls, _ = self.ask("hi", "Hello! How can I help with your dataset?")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["payload"]["kind"], "conversation")
        self.assertEqual(result["answer"], "Hello! How can I help with your dataset?")
        self.assertEqual(result["payload"], {"status": "success", "kind": "conversation",
                                             "message": "Hello! How can I help with your dataset?"})
        self.assertEqual(result["privacy_audit"]["sent_fields"],
                         ["column_names", "dtypes", "row_count", "null_counts", "question"])
        for sentinel in ("A1", "$1,200.50", "Books"):
            self.assertNotIn(sentinel, json.dumps(calls[0]))

    def test_formatted_currency_missing_placeholders(self):
        frame = pd.DataFrame({
            "amount": ["$10.00", "", "   ", "NaN", "N/A", "null", "None", "—", "$20.50"],
            "row_id": ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9"],
        })
        result, _ = execute(frame, Plan.model_validate({"steps": [
            {"action": "filter_rows", "column": "amount", "op": "is_missing"}]}))
        self.assertEqual(result["row_id"].tolist(), ["R2", "R3", "R4", "R5", "R6", "R7", "R8"])
        result, _ = execute(frame, Plan.model_validate({"steps": [
            {"action": "filter_rows", "column": "amount", "op": "gt", "value": "$15"}]}))
        self.assertEqual(result["row_id"].tolist(), ["R9"])

    def test_missing_value_semantics_and_compound_filters(self):
        result, _ = self.run_plan({"steps": [{"action": "filter_rows", "conditions": [
            {"column": "revenue", "op": "is_missing"}]}]})
        self.assertEqual(result["order_id"].tolist(), ["A2", "A3", "A6"])
        result, _ = self.run_plan({"steps": [{"action": "filter_rows", "column": "revenue", "op": "eq", "value": "N/A"}]})
        self.assertEqual(result["order_id"].tolist(), ["A2", "A3", "A6"])
        result, _ = self.run_plan({"steps": [{"action": "filter_rows", "conditions": [
            {"column": "category", "op": "eq", "value": "electronics"},
            {"column": "revenue", "op": "between", "value": ["$500", "$1,000"]}], "logic": "and"}]})
        self.assertEqual(result["order_id"].tolist(), ["A4"])
        result, _ = self.run_plan({"steps": [{"action": "filter_rows", "conditions": [
            {"column": "category", "op": "eq", "value": "Books"},
            {"column": "revenue", "op": "gt", "value": "$1,000"}], "logic": "or"}]})
        self.assertEqual(result["order_id"].tolist(), ["A1", "A3", "A5", "A6"])
        result, _ = self.run_plan({"steps": [{"action": "count_rows", "conditions": [
            {"column": "date", "op": "ge", "value": "2026-11-05"},
            {"column": "revenue", "op": "not_missing", "value": None}], "logic": "and"}]})
        self.assertEqual(result.iloc[0]["count"], 2)

    def test_group_sort_aliases_and_schema_execution(self):
        result, trace = self.run_plan({"steps": [
            {"action": "trim_whitespace", "columns": ["category"]},
            {"action": "group_aggregate", "columns": ["category"], "column": "revenue", "agg": "total"},
            {"action": "sort_top_n", "column": "sum_revenue", "limit": 2, "ascending": False},
        ]})
        self.assertEqual(result.columns.tolist(), ["category", "sum"])
        self.assertEqual(result["category"].tolist(), ["Books", "Clothing"])
        self.assertEqual(result["sum"].tolist(), [1200.5, 1200.5])
        self.assertEqual([entry["action"] for entry in trace], ["trim_whitespace", "group_aggregate", "sort_top_n"])
        described, _ = self.run_plan({"steps": [{"action": "schema"}]})
        self.assertEqual(described["column"].tolist(), ["order_id", "category", "revenue", "date", "note"])
        self.assertEqual(int(described.loc[described["column"] == "revenue", "missing"].iloc[0]), 3)

    def test_group_aggregate_http_returns_summary_and_chart(self):
        plan = {"steps": [{"action": "group_aggregate", "columns": ["category"], "column": "revenue", "agg": "sum"}]}
        result, calls, _ = self.ask("Total revenue by category", json.dumps(plan))
        self.assertEqual(result["status"], "success", result.get("answer"))
        self.assertEqual(result["payload"]["kind"], "query")
        self.assertEqual(result["payload"]["row_count"], 4)
        self.assertIn("4 result rows. Grouped/aggregated result:", result["answer"])
        self.assertEqual(result["chart"]["kind"], "bar")
        self.assertEqual(len(result["chart"]["points"]), 3)
        self.assertEqual(result["privacy_audit"]["raw_rows_sent"], 0)
        self.assertEqual(len(calls), 1)

    def test_invalid_requests_are_explicit(self):
        with self.assertRaisesRegex(ValueError, "Unknown columns: absent. Available columns: order_id"):
            self.run_plan({"steps": [{"action": "filter_rows", "column": "absent", "op": "eq", "value": 1}]})
        with self.assertRaisesRegex(ValueError, "Invalid or unsupported plan: action 'forecast_revenue' is not supported"):
            _parse_plan(json.dumps({"steps": [{"action": "forecast_revenue"}]}))
        with self.assertRaisesRegex(ValueError, "requires a non-missing value"):
            self.run_plan({"steps": [{"action": "filter_rows", "column": "revenue", "op": "gt", "value": None}]})
        with self.assertRaisesRegex(ValueError, "requires non-missing lower and upper values"):
            self.run_plan({"steps": [{"action": "filter_rows", "column": "revenue", "op": "between", "value": ["$1"]}]})

    def test_schema_question_detection_and_plain_text_helpers(self):
        for question in (
            "What columns are in this dataset?",
            "How many columns does the file have?",
            "Describe the dataset schema",
            "Sütunlar nədir?",
        ):
            self.assertTrue(is_schema_question(question), question)
        for question in (
            "Which rows have missing revenue?",
            "Total revenue by category",
            "How many rows have revenue above $1,000?",
        ):
            self.assertFalse(is_schema_question(question), question)
        self.assertIn("order_id", metadata_answer(sample_frame()))
        self.assertEqual(response_plain_text('```json\n{"answer":"Schema ready"}\n```'), "Schema ready")
        self.assertIsNone(try_parse_plan("Forecasting is not supported."))

    def test_schema_question_http_uses_metadata_without_rows(self):
        result, calls, preview = self.ask(
            "Which columns are in this dataset?",
            "The dataset has 6 rows and 5 columns.",
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["payload"]["kind"], "schema")
        self.assertEqual(result["answer"], "The dataset has 6 rows and 5 columns.")
        self.assertEqual(result["privacy_audit"]["raw_rows_sent"], 0)
        self.assertEqual(len(calls), 1)
        metadata = json.loads(calls[0]["messages"][1]["content"])
        self.assertEqual(metadata["column_names"], ["order_id", "category", "revenue", "date", "note"])
        self.assertEqual(metadata["null_counts"]["revenue"], 3)
        self.assertNotIn("$1,200.50", json.dumps(calls[0]))
        self.assertNotIn("A1", json.dumps(calls[0]))
        leaked_plan = json.dumps({"steps": [{"action": "filter_rows", "column": "revenue", "op": "is_missing"}]})
        result, calls, _ = self.ask("Which columns are in this dataset?", leaked_plan)
        self.assertEqual(result["payload"]["kind"], "schema")
        self.assertNotIn("rows", result["payload"])
        self.assertIn("Dataset has 6 rows and 5 columns.", result["answer"])
        self.assertEqual(len(calls), 1)

    def test_compound_plan_http_and_privacy_contract(self):
        plan = {"steps": [{"action": "filter_rows", "conditions": [
            {"column": "revenue", "op": "is_missing"}]}]}
        result, calls, preview = self.ask("Which rows are missing revenue?", json.dumps(plan))
        self.assertEqual(result["status"], "success", result.get("answer"))
        self.assertEqual(result["payload"]["kind"], "query")
        self.assertIn("3 result rows.", result["answer"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["privacy_audit"]["exact_outbound_payload"], calls[0])
        self.assertEqual(result["privacy_audit"]["exact_outbound_payload"], preview["body"])
        self.assertNotIn("$1,200.50", json.dumps(calls[0]))

    def test_unsupported_request_and_cleaning_summary(self):
        result, calls, _ = self.ask(
            "Forecast revenue for next month",
            "Forecasting is not supported. Supported actions include filtering, counting, grouping and cleaning.",
        )
        self.assertEqual(result["status"], "error")
        self.assertIn("Supported actions", result["answer"])
        self.assertEqual(len(calls), 1)
        plan = {"steps": [{"action": "deduplicate"}]}
        result, calls, _ = self.ask("Remove duplicate rows", json.dumps(plan))
        self.assertEqual(result["status"], "success", result.get("answer"))
        self.assertEqual(result["payload"]["kind"], "cleaning")
        self.assertIn("Executed locally in memory; original file unchanged.", result["answer"])
        self.assertNotIn("$1,200.50", result["answer"])
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
