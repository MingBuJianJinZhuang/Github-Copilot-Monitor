from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from api_client import get_copilot_data
from core_logic import aggregate_model_usage

def item(model="GPT", **fields):
    return {"product": "Copilot", "model": model, "grossQuantity": 1, **fields}

class TokenUsageTests(unittest.TestCase):
    def test_aggregates_token_categories_and_preserves_zero(self):
        models, total = aggregate_model_usage({"usageItems": [
            item(tokenInput=1200, tokenOutput=20, tokenImageInput=2, tokenImageOutput=0, tokenCacheRead=0, tokenCacheWrite=6),
            item(tokenInput=30, tokenOutput=5, tokenImageInput=1, tokenImageOutput=0, tokenCacheRead=0, tokenCacheWrite=10),
            item("Other"),
            item(tokenInput=999, product="Actions"),
        ]}, include_tokens=True)
        self.assertEqual(total, 3)
        self.assertEqual(models["GPT"]["token_counts"], {
            "tokenInput":1230,"tokenOutput":25,"tokenImageInput":3,
            "tokenImageOutput":0,"tokenCacheRead":0,"tokenCacheWrite":16})
        self.assertTrue(all(v is None for v in models["Other"]["token_counts"].values()))

    def test_missing_and_invalid_values_are_not_zero(self):
        models, _ = aggregate_model_usage({"usageItems": [
            item(tokenInput=12, tokenOutput=0, tokenCacheRead=True, tokenCacheWrite=-1),
            item(tokenOutput=0, tokenCacheRead=9, tokenCacheWrite=10),
        ]}, include_tokens=True)
        c = models["GPT"]["token_counts"]
        self.assertIsNone(c["tokenInput"])
        self.assertEqual(c["tokenOutput"], 0)
        self.assertIsNone(c["tokenCacheRead"])
        self.assertIsNone(c["tokenCacheWrite"])

    @patch("api_client.calculate_quota_status", return_value=None)
    @patch("api_client.requests.get")
    def test_collection_cutoff_and_opt_in(self, get, _quota):
        get.return_value.json.return_value = {"usageItems":[item(tokenInput=0)]}
        for period, enabled, expected in [
            (date(2026,11,30),True,False),(date(2026,12,1),False,False),(date(2026,12,1),True,True)
        ]:
            get.reset_mock()
            _, models, total = get_copilot_data("test","fake",period,include_tokens=enabled)
            self.assertEqual(total,1)
            self.assertEqual("token_counts" in models["GPT"],expected)
            self.assertEqual(get.call_count,2)
            self.assertEqual(get.call_args.kwargs["params"],{"year":period.year,"month":period.month})

if __name__ == "__main__":
    unittest.main()
