"""Scripted call events, keyed in the same order as the assignment."""
from .models import Event

CASES = (
    ("7", "", "invalid_key"),
    ("no_answer", "", "no_answer"),
    ("1", "Actually, I will not be home", "clarify"),
    ("1", "Come sometime after lunch, maybe", "clarify"),
    ("3", "AC leaking, near Lotus Park, at 9 am", "slot_full"),
    ("1", "There is a burning smell from the appliance", "urgent"),
    ("1", "How much will the repair cost?", "handoff"),
    ("1", "Do not call me again", "opt_out"),
    ("2", "", "cancelled"),
    ("1", "मेरा एसी ठंडा नहीं कर रहा है, शिव मंदिर के पास, शाम 5 बजे", "confirmed"),
)


def batch():
    for i, (key, text, _) in enumerate(CASES, 1):
        yield Event(customer=f"C{i:02}", key=key, text=text, event_id=f"demo-{i:02}")
