import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import api_client
import data_service
import database
import requests


class UsageRegressionTests(unittest.TestCase):
    @patch("api_client.requests.get")
    def test_billing_survives_unavailable_internal_quota(self, get):
        quota, bill = Mock(), Mock()
        quota.raise_for_status.side_effect = requests.HTTPError("private detail")
        bill.json.return_value = {"usageItems": [
            {"product": "Copilot AI Credits", "model": "example", "grossQuantity": 3},
            {"product": "Actions", "model": "example", "grossQuantity": 100},
        ]}
        get.side_effect = [quota, bill]

        parsed_quota, models, total = api_client.get_copilot_data(
            "example", "test-token", date(2024, 2, 29)
        )
        self.assertIsNone(parsed_quota)
        self.assertEqual(models["example"]["gross_quantity"], 3)
        self.assertEqual(total, 3)
        self.assertEqual(get.call_args.kwargs["params"], {"year": 2024, "month": 2})

    @patch("api_client.requests.get")
    def test_backfill_rejects_missing_usage_list(self, get):
        get.return_value.json.return_value = {}
        result = api_client.fetch_daily_usage_backfill(
            "example", 2024, 2, "test-token", [29]
        )
        self.assertEqual(result, {})

    @patch.object(database, "_get_supabase_client")
    def test_backfill_builds_one_batch_from_daily_billing(self, get_client):
        rpc = get_client.return_value.rpc
        rpc.return_value.execute.return_value.data = 2
        days = {
            "2024-02-02": {"models": {"example": 3, "other": 5}},
            "2024-02-01": {"models": {"example": 2}},
        }
        self.assertEqual(database.backfill_history(days, "example"), 2)
        rpc.assert_called_once_with("save_copilot_usage", {
            "p_username": "example",
            "p_snapshots": [
                {"record_date": "2024-02-01", "billed_credits": 2, "models": {"example": 2}},
                {"record_date": "2024-02-02", "billed_credits": 10,
                 "models": {"example": 5, "other": 5}},
            ],
        })

    @patch.object(database, "_get_supabase_client")
    def test_live_snapshot_writes_once_without_quota(self, get_client):
        collected = datetime(2024, 2, 29, tzinfo=timezone.utc)
        database.save_daily_usage("example", collected, None, 3, {"example": 3})
        rpc = get_client.return_value.rpc
        rpc.assert_called_once_with("save_copilot_usage", {
            "p_username": "example",
            "p_snapshots": [{
                "record_date": "2024-02-29", "collected_at": collected.isoformat(),
                "included_credits": None, "used_credits": None, "remaining_credits": None,
                "billed_credits": 3, "models": {"example": 3},
            }],
        })

    @patch.object(data_service, "get_copilot_data", return_value=(None, {}, 0))
    @patch.object(data_service, "st")
    def test_cache_keeps_collection_time_and_expires_between_dates(self, streamlit, fetch):
        streamlit.session_state = {}
        clock = Mock(wraps=datetime)
        first_time = datetime(2024, 2, 29, 23, 59).astimezone()
        clock.now.return_value = first_time
        with patch.object(data_service, "datetime", clock):
            first = data_service.load_dashboard_data("example", "test-token", False)
            cached = data_service.load_dashboard_data("example", "test-token", False)
            self.assertEqual(cached.data_source, "cache")
            self.assertEqual(cached.collected_at, first.collected_at)
            fetch.assert_called_once()
            clock.now.return_value = first_time + timedelta(minutes=2)
            new_data = data_service.load_dashboard_data("example", "test-token", False)
            self.assertEqual(new_data.data_source, "live")
            self.assertEqual(fetch.call_count, 2)

    @patch.object(database, "_get_supabase_client")
    def test_history_uses_billing_values_and_leap_month_range(self, get_client):
        query = get_client.return_value.table.return_value
        for method in ("select", "eq", "gte", "lte", "order", "is_"):
            getattr(query, method).return_value = query
        query.not_ = query
        query.execute.return_value.data = [{"record_date": "2024-02-29", "billed_credits": 7}]
        self.assertEqual(database.get_total_usage_history(2024, 2, "example"), [
            ("2024-02-29", 7),
        ])
        query.eq.assert_called_once_with("username", "example")
        query.gte.assert_called_once_with("record_date", "2024-02-01")
        query.lte.assert_called_once_with("record_date", "2024-02-29")
