"""A short-lived state graph per inbound turn. Persistence enables follow-up turns."""
import os
from typing import TypedDict

from langchain_core.exceptions import OutputParserException
from langgraph.graph import StateGraph, START, END
from pydantic import ValidationError
from openai import OpenAIError

from .faq import retrieve
from .language import extract, guard
from .models import ASK, MENU, Decision, Event
from .store import Conflict


MODEL_ERRORS = (OpenAIError, OutputParserException, ValidationError, TimeoutError, ValueError, RuntimeError)


class State(TypedDict, total=False):
    campaign: str
    event: dict
    visit: dict
    context: dict
    intent: str
    decision: dict
    result: dict


def build_graph(store, extractor=extract):
    def calling(state):
        ev = Event.model_validate(state["event"])
        saved, visit = store.previous(state["campaign"], ev)
        if saved:
            return {"result": saved, "intent": "duplicate"}
        if visit["status"] in {"urgent", "handoff"} and guard(ev.text) not in {"opt_out", "urgent"}:
            raise Conflict("This visit is with human support. Automated calls are paused.")
        if visit["do_not_call"] or visit["status"] == "cancelled":
            raise Conflict("Call suppressed. The customer opted out or the visit was cancelled.")
        last = visit["last"]
        transcript = list(last.get("transcript", []))
        if not transcript or ev.key:
            transcript.append({"agent": MENU})
        if ev.key:
            transcript.append({"customer": ev.key})
        key = ev.key or last.get("key", "")
        if ev.key in ("1", "3") and ev.text:
            transcript.append({"agent": ("Thanks for confirming. " if key == "1" else "Let's find another slot. ") + ASK})
        if ev.text:
            transcript.append({"customer": ev.text})
        context = dict(key=key, transcript=transcript, details=last.get("details", {}).copy(),
                       steps=["calling"], attempts=last.get("attempts", 0), faq=None,
                       engine=os.getenv("EXTRACTOR", "rules"))
        if ev.key == "3":
            context["details"].pop("preferred_time", None)
        priority = guard(ev.text)
        if priority in {"opt_out", "urgent"}:
            intent = priority
        elif ev.key == "no_answer":
            intent = "no_answer"
        elif ev.key == "2":
            intent = "cancel"
        elif key not in ("1", "3") and priority != "question":
            intent = "invalid_key"
        elif not ev.text:
            intent = "collect"
        else:
            intent = "extract"
        return {"visit": visit, "context": context, "intent": intent}

    def detail(state):
        ctx = state["context"]
        ctx["steps"].append("detail")
        try:
            parsed = extractor(state["event"]["text"])
            fields = parsed.model_dump(exclude_none=True)
            intent = fields.pop("intent")
            if intent == "unclear":
                fields.pop("preferred_time", None)
            ctx["details"].update(fields)
        except MODEL_ERRORS as exc:
            intent = "model_error"
            ctx["error"] = type(exc).__name__
        return {"context": ctx, "intent": intent}

    def knowledge(state):
        ctx = state["context"]
        ctx["steps"].append("retrieve")
        try:
            ctx["faq"] = retrieve(state["event"]["text"])
        except MODEL_ERRORS as exc:
            ctx["error"] = type(exc).__name__
            return {"context": ctx, "intent": "model_error"}
        return {"context": ctx, "intent": "known" if ctx["faq"] else "unknown"}

    def decide(state):
        ctx, intent = state["context"], state["intent"]
        ctx["steps"].append("decision")
        ctx["intent"] = intent
        d = ctx["details"]
        previous = state["visit"]["status"]
        if intent == "cancel":
            action = Decision(status="cancelled", reason="Customer explicitly cancelled.",
                              reply="Your visit is cancelled. Thank you for letting us know.")
        elif intent == "opt_out":
            action = Decision(status="opt_out", reason="Stop-call request recorded. No more calls.",
                              reply="We will not call you again. Your appointment is unchanged.")
        elif intent in ("urgent", "unknown", "model_error"):
            reason, reply = {
                "urgent": ("Possible appliance hazard. Urgent human review required.", "I'm escalating this to our urgent support team now."),
                "unknown": ("No reliable answer in the service guide.", "I don't have that information. A specialist will help."),
                "model_error": ("Detail extraction failed. Reservation unchanged.", "I couldn't verify your details. A person will help."),
            }[intent]
            action = Decision(status="urgent" if intent == "urgent" else "handoff", reason=reason, reply=reply, human=True)
        elif intent == "known":
            action = Decision(status="answered", reason="Answer supported by " + ctx["faq"]["source"] + ".",
                              reply=ctx["faq"]["answer"] + " " + (ASK if ctx["key"] in ("1","3") else MENU))
        elif intent == "collect":
            action = Decision(status="collecting", reason="Waiting for the three visit details.",
                              reply=("Thanks for confirming. " if ctx["key"] == "1" else "Let’s reschedule. ") + ASK)
        elif intent in ("invalid_key", "no_answer"):
            ctx["attempts"] += 1
            if ctx["attempts"] >= 2:
                action = Decision(status="handoff", human=True, reason="Retry limit reached. Reservation held.",
                                  reply="Call ended. Sent for manual review.")
            elif intent == "invalid_key":
                action = Decision(status="invalid_key", reason="Invalid digit. One retry allowed.", reply=MENU)
            else:
                action = Decision(status="no_answer", reason="No answer. One manual retry queued.",
                                  reply="No connection. Visit remains unconfirmed.")
        else:
            if intent in ("unavailable", "unclear"):
                d.pop("preferred_time", None)
            fields = ("problem", "landmark", "preferred_time")
            missing = [field.replace("_", " ") for field in fields if not d.get(field)]
            if intent in ("unavailable", "unclear") or missing:
                # A caller can provide each field separately. Escalate a stalled
                # clarification, but allow a useful reply to advance the call.
                last = state["visit"]["last"]
                prior = last.get("details", {})
                progressed = any(d.get(field) and not prior.get(field) for field in fields)
                reversal = intent == "unavailable" and last.get("intent") != "unavailable"
                if previous == "clarify" and not progressed and not reversal:
                    action = Decision(status="handoff", human=True, reason="Still unclear after a follow-up.",
                                      reply="A team member will help confirm this visit.")
                elif intent == "unavailable":
                    action = Decision(status="clarify", reason="Customer is now unavailable. Confirmation paused.",
                                      reply="Would you like to cancel (2) or reschedule (3)?")
                elif intent == "unclear":
                    action = Decision(status="clarify", reason="Time or intent is ambiguous.",
                                      reply="Which exact time works for you? 09:00, 11:00, 14:00 or 17:00?")
                else:
                    action = Decision(status="clarify", reason="Missing " + ", ".join(missing) + ".",
                                      reply="Please tell me your " + ", ".join(missing) + ".")
            else:
                action = Decision(status="allocate", reason="Complete details.", reply="Checking availability.")
        return {"context": ctx, "decision": action.model_dump()}

    def human(state):
        ctx = state["context"]
        ctx["steps"].append("human_handoff")
        ctx["queue"] = "urgent" if state["decision"]["status"] == "urgent" else "support"
        return {"context": ctx}

    def save(state):
        ctx = state["context"]
        ctx["steps"].append("persist")
        doc = store.commit(state["campaign"], Event.model_validate(state["event"]), state["visit"],
                           Decision.model_validate(state["decision"]), ctx)
        return {"result": doc}

    g = StateGraph(State)
    for name, fn in [("calling", calling), ("detail", detail), ("knowledge", knowledge),
                     ("decision", decide), ("human_handoff", human), ("persist", save)]:
        g.add_node(name, fn)
    g.add_edge(START, "calling")
    g.add_conditional_edges("calling", lambda s: {"extract":"detail", "duplicate":END}.get(s["intent"],"decision"),
                            ["detail", "decision", END])
    g.add_conditional_edges("detail", lambda s: "knowledge" if s["intent"] == "question" else "decision",
                            ["knowledge", "decision"])
    g.add_edge("knowledge", "decision")
    g.add_conditional_edges("decision", lambda s: "human_handoff" if s["decision"]["human"] else "persist",
                            ["human_handoff","persist"])
    g.add_edge("human_handoff", "persist")
    g.add_edge("persist", END)
    return g.compile(name="VisitDesk")


def handle(graph, campaign, event, **config):
    inputs = {"campaign": campaign, "event": event.model_dump()}
    return graph.invoke(inputs, config=config)["result"]
