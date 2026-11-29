from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging

import streamlit as st

import database
from api_client import fetch_daily_usage_backfill, get_copilot_data

logger = logging.getLogger(__name__)

BILLING_CACHE_TTL = timedelta(minutes=15)


@dataclass
class DashboardData:
    quota_info: dict | None
    models: dict
    total_gross: float
    current_models_usage: dict
    update_time_str: str
    data_source: str
    collected_at: datetime | None = None


class DashboardDataUnavailable(RuntimeError):
    """当无法获取到有效的 dashboard 数据时抛出此异常。"""


def load_total_usage_history(year: int, month: int, username: str):
    return database.get_total_usage_history(year, month, username)


def load_model_usage_history(year: int, month: int, username: str):
    return database.get_model_usage_history(year, month, username)


def fetch_backfill_data(
    username: str,
    year: int,
    month: int,
    token: str,
    days: list[int],
):
    return fetch_daily_usage_backfill(username, year, month, token, days)


def load_dashboard_data(
    current_user: str, current_token: str, force_refresh: bool
) -> DashboardData:
    """会话内缓存已解析的用量。账单失败时回退到已保存的历史。"""
    now = datetime.now().astimezone()
    cached = st.session_state.get("copilot_dashboard")
    if cached:
        account, data = cached
        if (
            not force_refresh
            and account == current_user
            and data.collected_at.date() == now.date()
            and timedelta(0) <= now - data.collected_at < BILLING_CACHE_TTL
        ):
            return replace(data, data_source="cache")
    st.session_state.pop("copilot_dashboard", None)
    try:
        quota, models, total = get_copilot_data(current_user, current_token, now.date())
    except Exception as error:
        logger.warning("GitHub 账单暂不可用 (%s)", type(error).__name__)
    else:
        data = DashboardData(
            quota_info=quota,
            models=models,
            total_gross=total,
            current_models_usage={
                model: stats["gross_quantity"] for model, stats in models.items()
            },
            update_time_str=now.strftime("%Y-%m-%d %H:%M:%S %Z"),
            data_source="live",
            collected_at=now,
        )
        st.session_state["copilot_dashboard"] = (current_user, data)
        return data

    try:
        history = load_total_usage_history(now.year, now.month, current_user)
        latest_quota = database.get_latest_total_usage(current_user)
        if not history and not latest_quota:
            raise DashboardDataUnavailable("无法读取账单或历史数据。")
        quota = None
        if latest_quota:
            record_date, included, used, remaining = latest_quota
            quota = {
                "included_credits": included,
                "used_credits": used,
                "remaining_credits": remaining,
                "plan": "未知",
                "reset_time_text": "未知",
                "remaining_time_text": "未知",
                "snapshot_date": record_date,
            }
        if history:
            bill_date, total = history[-1]
            model_usage = dict(database.get_latest_model_usage(current_user, bill_date))
            updated = f"账单日期 {bill_date}"
        else:
            total, model_usage = 0.0, {}
            updated = "当月无可用账单快照"
        models = {
            name: {
                "gross_quantity": amount, "gross_amount": None,
                "percentage": amount / total * 100 if total else 0,
            }
            for name, amount in model_usage.items()
        }
        return DashboardData(quota, models, total, model_usage, updated, "offline")
    except Exception as error:
        logger.warning("历史数据暂不可用 (%s)", type(error).__name__)
        raise DashboardDataUnavailable("无法读取账单或历史数据。") from None
