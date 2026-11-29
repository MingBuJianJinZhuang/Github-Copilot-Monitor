import json
import sys
from datetime import date

from logger_setup import setup_logger
from api_client import get_copilot_data
from core_logic import (
    build_desktop_payload,
    empty_quota_info,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

setup_logger()


def main(username: str, token: str):
    # 1. 获取原始数据
    quota_info, models, total_gross = get_copilot_data(username, token, date.today())

    # 2. 计算配额与时间信息
    quota_info = quota_info or empty_quota_info()

    # 3. Build a desktop-client-friendly JSON response.
    print(json.dumps(
        build_desktop_payload(quota_info, models, total_gross),
        ensure_ascii=False,
        indent=2,
    ))

# if __name__ == "__main__":
#     main(username, token)
