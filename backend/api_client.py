import logging
import time
import requests
import calendar

from datetime import date
from dotenv import load_dotenv

from core_logic import aggregate_model_usage, calculate_quota_status

load_dotenv()


# 获取当前模块的 logger
logger = logging.getLogger(__name__)

TOKEN_USAGE_START = date(2026, 12, 1)


def get_copilot_data(username: str, token: str, period: date, *, include_tokens: bool = False):
    """独立读取配额和账单。配额不可用时保留账单。"""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token.strip()}",
        "X-GitHub-Api-Version": "2026-03-10",
    }
    quota = None
    try:
        # `quota_snapshots` 是 Copilot UI 使用的数据源。
        response = requests.get(
            "https://api.github.com/copilot_internal/user",
            headers=headers,
            timeout=10,
        )
        response.raise_for_status()
        quota = calculate_quota_status(response.json())
    except (requests.RequestException, ValueError, TypeError, AttributeError) as error:
        logger.warning("GitHub 配额暂不可用 (%s)", type(error).__name__)

    response = requests.get(
        f"https://api.github.com/users/{username}/settings/billing/ai_credit/usage",
        headers=headers,
        params={"year": period.year, "month": period.month},
        timeout=30,
    )
    response.raise_for_status()
    usage = response.json()
    if not isinstance(usage, dict) or not isinstance(usage.get("usageItems"), list):
        raise ValueError("GitHub 账单用量列表无效")
    models, total = aggregate_model_usage(
        usage,
        include_tokens=include_tokens and period.replace(day=1) >= TOKEN_USAGE_START,
    )
    return quota, models, total


def fetch_daily_usage_backfill(
    username: str,
    year: int,
    month: int,
    token: str,
    days: list[int] | None = None,
):
    """
    回填指定月份的历史数据。
    返回格式 为 { "YYYY-MM-DD": {"total": float, "models": {model_name: float}} }
    """
    today = date.today()
    daily_results = {}
    Headers = {
                "Accept": "application/json",
                "Authorization": f"Bearer {token.strip()}",
                "X-GitHub-Api-Version": "2026-03-10",
            }
    # ================= 严谨的天数判断逻辑 =================
    # 1. 获取该月准确的天数 (例如 28, 29, 30, 31)
    _ , days_in_month = calendar.monthrange(year, month)

    if (today.year == year and today.month == month):
        # 2. 如果是当前月：只回填到昨天（今天由正常流程负责）
        last_day = today.day - 1
    elif (year < today.year) or (year == today.year and month < today.month):
        # 3. 如果是过去的月份：回填该月的完整天数
        last_day = days_in_month
    else:
        # 4. 如果是未来月份：直接返回空（禁止回填未来）
        logger.error("不能回填未来的数据。")
        return {}

    requested_days = (
        list(range(1, last_day + 1))
        if days is None
        else sorted({day for day in days if 1 <= day <= last_day})
    )
    logger.info(
        "开始回填历史数据：%s 天，范围：%s",
        len(requested_days),
        ", ".join(f"{year}-{month:02d}-{day:02d}" for day in requested_days),
    )

    for day in requested_days:
        # 构建请求 URL 和参数
        url = f"https://api.github.com/users/{username}/settings/billing/ai_credit/usage"
        params = {"year": year, "month": month, "day": day}
        try:
            response = requests.get(url, headers=Headers, params=params, timeout=30)
            if not response.ok:
                logger.error("回填请求失败：HTTP %s", response.status_code)
                continue
            day_data = response.json()
            if not isinstance(day_data.get("usageItems"), list):
                logger.warning("回填响应缺少用量列表：%s", params)
                continue
            models, daily_total_usage = aggregate_model_usage(day_data)
            daily_model_usage = {
                model: stats["gross_quantity"] for model, stats in models.items()
            }

            date_str = f"{year}-{month:02d}-{day:02d}"
            daily_results[date_str] = {
                "total": daily_total_usage,
                "models": daily_model_usage,
            }

            time.sleep(0.5)  # 避免请求过快
        except Exception as e:
            logger.warning("回填日期 %s-%02d-%02d 失败 (%s)", year, month, day, type(e).__name__)
            continue
    logger.info(f"历史数据回填完成，共回填 {len(daily_results)} 天的数据。")

    return daily_results
                    
