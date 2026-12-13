import logging
from calendar import monthrange
from datetime import date, datetime
from typing import Any

from supabase import Client, create_client

logger = logging.getLogger(__name__)

_supabase_client: Client | None = None


def _get_supabase_client() -> Client:
    """获取缓存的 Supabase 客户端。"""
    global _supabase_client
    if _supabase_client is not None:
        return _supabase_client

    import streamlit as st

    config = st.secrets

    def get_secret(name: str) -> Any:
        return config[name] if name in config else None

    supabase_config = get_secret("supabase")
    if not hasattr(supabase_config, "get"):
        supabase_config = {}

    supabase_url = (
        get_secret("SUPABASE_URL")
        or get_secret("supabase_url")
        or supabase_config.get("url")
    )
    supabase_key = (
        get_secret("SUPABASE_SERVICE_ROLE_KEY")
        or get_secret("SUPABASE_SERVICE_KEY")
        or supabase_config.get("service_role_key")
        or supabase_config.get("service_key")
        or get_secret("SUPABASE_KEY")
        or get_secret("supabase_key")
        or supabase_config.get("key")
    )

    missing = []
    if not supabase_url:
        missing.append("SUPABASE_URL")
    if not supabase_key:
        missing.append("SUPABASE_KEY")
    if missing:
        raise RuntimeError(
            "Streamlit Secrets 中缺少 "
            f"{'、'.join(missing)}。请配置顶层同名键，或配置 [supabase] "
            "下的 url 和 key。"
        )

    _supabase_client = create_client(supabase_url, supabase_key)
    logger.info(
        "Supabase 客户端初始化完成；请确认使用的是 service_role/secret key，"
        "否则启用 RLS 后无法写入数据。"
    )
    return _supabase_client


def _rows(response: Any) -> list[dict[str, Any]]:
    """提取 Supabase 查询结果。"""
    return response.data or []


def initialize_database(username: str):
    """检查 Supabase 连接是否可用。"""
    try:
        _get_supabase_client()
        logger.info("Supabase 数据库连接初始化完成，当前用户：%s", username)
    except Exception as error:
        logger.warning("Supabase 初始化失败 (%s)", type(error).__name__)
        raise


def save_daily_usage(
    username: str,
    collected_at: datetime,
    quota: dict | None,
    billed_credits: float,
    model_usage: dict,
    *,
    client: Client | None = None,
):
    """保存同一采集时间的账单和额度；可注入客户端供 FastAPI 使用。"""
    db_client = client if client is not None else _get_supabase_client()
    db_client.rpc("save_copilot_usage", {
        "p_username": username,
        "p_snapshots": [{
            "record_date": collected_at.date().isoformat(),
            "collected_at": collected_at.isoformat(),
            "included_credits": quota["included_credits"] if quota else None,
            "used_credits": quota["used_credits"] if quota else None,
            "remaining_credits": quota["remaining_credits"] if quota else None,
            "billed_credits": billed_credits,
            "models": model_usage,
        }],
    }).execute()


def get_total_usage_history(
    years: int, months: int, username: str, *, client: Client | None = None
):
    """获取当前用户的总额度历史记录。"""
    first_day = date(years, months, 1).isoformat()
    last_day = date(years, months, monthrange(years, months)[1]).isoformat()
    client = client if client is not None else _get_supabase_client()
    response = client.table("total_daily_usage").select(
        "record_date,billed_credits"
    ).eq("username", username).not_.is_("billed_credits", "null").gte("record_date", first_day).lte(
        "record_date", last_day
    ).order("record_date").execute()
    return [
        (row["record_date"], row["billed_credits"])
        for row in _rows(response)
    ]


def get_model_usage_history(
    years: int, months: int, username: str, *, client: Client | None = None
):
    """获取当前用户的模型用量历史记录。"""
    first_day = date(years, months, 1).isoformat()
    last_day = date(years, months, monthrange(years, months)[1]).isoformat()
    client = client if client is not None else _get_supabase_client()
    response = client.table("model_daily_usage").select(
        "record_date,model_name,used_credits"
    ).eq("username", username).gte("record_date", first_day).lte(
        "record_date", last_day
    ).order("record_date").execute()
    return [
        (row["record_date"], row["model_name"], row["used_credits"])
        for row in _rows(response)
    ]


def get_latest_total_usage(username: str):
    """获取当前用户最新的总额度记录。"""
    response = _get_supabase_client().table("total_daily_usage").select(
        "record_date,included_credits,used_credits,remaining_credits"
    ).eq("username", username).gt("included_credits", 0).order(
        "record_date", desc=True
    ).limit(1).execute()
    rows = _rows(response)
    if not rows:
        return None
    row = rows[0]
    return (
        row["record_date"],
        row["included_credits"],
        row["used_credits"],
        row["remaining_credits"],
    )


def get_latest_model_usage(username: str, target_date: str):
    """获取当前用户指定日期的模型用量。"""
    response = _get_supabase_client().table("model_daily_usage").select(
        "model_name,used_credits"
    ).eq("username", username).eq(
        "record_date", target_date
    ).execute()
    return [
        (row["model_name"], row["used_credits"])
        for row in _rows(response)
    ]


def backfill_history(daily_results: dict, username: str, *, client: Client | None = None):
    """从月初累计账单用量，整批写入缺失或旧口径日期。"""
    models: dict[str, float] = {}
    snapshots = []
    for record_date, result in sorted(daily_results.items()):
        for model, amount in result["models"].items():
            models[model] = models.get(model, 0.0) + amount
        snapshots.append({
            "record_date": record_date,
            "billed_credits": sum(models.values()),
            "models": models.copy(),
        })
    db_client = client if client is not None else _get_supabase_client()
    return db_client.rpc("save_copilot_usage", {
        "p_username": username,
        "p_snapshots": snapshots,
    }).execute().data
