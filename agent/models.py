"""Shared data contracts. One graph run handles one inbound event."""
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

SLOTS = ("09:00", "11:00", "14:00", "17:00")
IST = timezone(timedelta(hours=5, minutes=30))
MENU = "Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule."
ASK = "What is the appliance problem, nearest landmark and preferred time tomorrow?"
NAMES = ("Aarav Shah", "Nisha Rao", "Kabir Das", "Leela Iyer", "Rohan Jain",
         "Sara Khan", "Neha Joshi", "Dev Patel", "Mira Roy", "Isha Sen",
         "Aditya Paul", "Zoya Ali", "Kunal Mehta", "Riya Naik")
TECHS = ("Priya Nair", "Aman Rao", "Sahil Jain")


def tomorrow() -> str:
    return (datetime.now(IST).date() + timedelta(days=1)).isoformat()


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    customer: str = Field(pattern=r"^C(0[1-9]|10)$")
    key: str = Field(default="", pattern=r"^([0-9*#]|no_answer)?$")
    text: str = Field(default="", max_length=800)
    event_id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[\w-]{1,64}$")

    @model_validator(mode="after")
    def valid_response(self):
        if not (self.key or self.text) or (self.key == "no_answer" and self.text):
            raise ValueError("Provide a key or a message. No answer cannot include speech.")
        return self


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    problem: str | None = Field(max_length=200)
    landmark: str | None = Field(max_length=120)
    preferred_time: str | None = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    intent: Literal["details", "unavailable", "urgent", "opt_out", "unclear", "cancel", "question"]


class Decision(BaseModel):
    status: str
    reason: str
    reply: str
    human: bool = False
    alternatives: list[str] = Field(default_factory=list)
    promoted: str | None = None
    technician: str | None = None
    slot: str | None = None
