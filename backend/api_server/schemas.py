from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, FiniteFloat


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["copilot-monitor"] = "copilot-monitor"


class Quota(BaseModel):
    included_credits: FiniteFloat
    used_credits: FiniteFloat
    remaining_credits: FiniteFloat
    used_percentage: FiniteFloat
    plan: str
    account_status: str
    reset_date: str
    remaining_time: str


class BilledModel(BaseModel):
    name: str
    billed_credits: FiniteFloat


class ModelUsage(BilledModel):
    percentage: FiniteFloat


class CurrentUsage(BaseModel):
    quota: Quota | None
    billed_credits: FiniteFloat
    models: list[ModelUsage]
    updated_at: datetime


class DailyUsage(BaseModel):
    record_date: date
    billed_credits: FiniteFloat
    models: list[BilledModel]


class History(BaseModel):
    year: int
    month: int
    days: list[DailyUsage]
