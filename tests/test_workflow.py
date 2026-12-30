from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy.exc import IntegrityError
from agent.demo import batch, CASES
from agent.graph import build_graph, handle
from agent.language import rules, exact_time, extract
from agent.models import Details, Event
from agent.store import Conflict, execute


def turn(world, cid="C01", key="", text="", **extra):
    _, run, graph = world
    return handle(graph, run, Event(customer=cid, key=key, text=text, **extra))


def state(world):
    return world[0].snapshot(world[1])


@pytest.mark.parametrize("index", range(10))
def test_assignment(world, index):
    ev = list(batch())[index]
    outcome = handle(world[2], world[1], ev)
    assert outcome["decision"]["status"] == CASES[index][2]
    assert outcome["decision"]["reason"] and outcome["decision"]["reply"]
    assert outcome["decision"]["human"] == (index in (5,6))
    assert state(world)["documents"][0] == outcome
    assert outcome["event"]["key"] == ev.key
    if index == 4:
        assert outcome["decision"]["alternatives"] == ["17:00"]
    if index == 6:
        assert "₹" not in outcome["decision"]["reply"]
    if index == 9:
        assert outcome["details"]["preferred_time"] == "17:00"


def test_repeat_day_is_idempotent(world):
    store, run, graph = world
    for _ in range(2):
        for ev in batch():
            handle(graph,run,ev)
    snap = store.snapshot(run)
    assert snap["day"]["revision"] == len(snap["documents"]) == 10
    assert len(snap["waiting"]) == 3
    assert len({(x["technician"], x["slot"]) for x in snap["schedule"]}) == 10
    assert {d["customer"] for d in snap["documents"] if d["decision"]["human"]} == {"C06","C07"}


def test_move_after_full_retains_details(world):
    first = turn(world, "C05", "3", "AC leaking, near Park, 09:00")
    assert first["decision"]["alternatives"] == ["17:00"]
    assert next(x["slot"] for x in state(world)["schedule"] if x["customer"]=="C05") == "11:00"
    doc = turn(world, "C05", text="17:00")
    assert doc["decision"]["status"] == "rescheduled"
    assert doc["decision"]["promoted"] == "C11"
    assert doc["details"]["landmark"] == "Park"
    assert len(state(world)["schedule"])==11


def test_no_waitlist(world):
    store, run, _ = world
    with store.db.begin() as c:
        execute(c, "DELETE FROM waiting_list WHERE campaign=:run", run=run)
    assert turn(world,key="2")["decision"]["promoted"] is None
    assert len(state(world)["schedule"]) == 9


def test_fresh_key_and_partial_answers(world):
    assert turn(world,key="1")["decision"]["status"] == "collecting"
    assert turn(world,text="AC leaking, near Market")["decision"]["status"] == "clarify"
    assert turn(world,text="9 am")["decision"]["status"] == "confirmed"
    assert state(world)["documents"][0]["details"]["problem"] == "AC leaking"


def test_caller_gives_one_field_per_turn(world):
    assert turn(world, key="1", text="AC leaking")["decision"]["status"] == "clarify"
    follow_up = turn(world, text="near Market")
    assert follow_up["decision"]["status"] == "clarify"
    assert follow_up["decision"]["reply"] == "Please tell me your preferred time."
    final = turn(world, text="9 am")
    assert final["decision"]["status"] == "confirmed"
    assert final["details"] == {"problem": "AC leaking", "landmark": "Market", "preferred_time": "09:00"}


def test_unavailable_does_not_free_time(world):
    turn(world,key="1",text="AC leaking, near Market, 9 am")
    doc=turn(world,text="I won't be home")
    assert doc["decision"]["status"] == "clarify"
    assert len(state(world)["waiting"])==4
    assert turn(world,key="2")["decision"]["promoted"] == "C11"


@pytest.mark.parametrize("key", ["7","no_answer"])
def test_retry_cap(world,key):
    turn(world,key=key)
    assert turn(world,key=key)["decision"]["human"]
    with pytest.raises(Conflict):
        turn(world,key="1")


def test_ambiguous_twice(world):
    turn(world,key="3",text="maybe")
    assert turn(world,text="sometime later")["decision"]["human"]


def test_opt_out_before_llm(world):
    assert turn(world,text="मुझे कॉल मत करो")["decision"]["status"]=="opt_out"
    assert state(world)["visits"][0]["do_not_call"]
    with pytest.raises(Conflict):
        turn(world,key="1")
    assert state(world)["day"]["revision"]==1


def test_hazard_overrides_key(world):
    doc=turn(world,key="2",text="smoke from the AC")
    assert doc["queue"]=="urgent" and doc["decision"]["human"]
    assert "human_handoff" in doc["steps"]
    assert len(state(world)["waiting"])==4


@pytest.mark.parametrize("question,amount",[
    ("What is the inspection fee?","₹299"), ("जाँच शुल्क कितना है?","₹299"),
    ("How much is AC cleaning?","₹599"), ("What is the labour warranty?","30 days"),
])
def test_faq_and_resume(world,question,amount):
    doc=turn(world,key="1",text=question)
    assert amount in doc["decision"]["reply"] and doc["faq"]["source"]
    assert turn(world,text="AC noisy, near SBI, 9 am")["decision"]["status"]=="confirmed"


@pytest.mark.parametrize("question",["What does AC installation cost?","What is the cost of a replacement compressor?",
                                    "What is the inspection and AC cleaning fee?", "How much for repair cost and inspection?"])
def test_unsupported_or_multiple(world,question):
    doc=turn(world,key="1",text=question)
    assert doc["decision"]["human"] and not doc["faq"]


def test_id_reuse_conflict(world):
    turn(world,key="1",event_id="shared")
    with pytest.raises(Conflict):
        turn(world,key="2",event_id="shared")
    assert len(state(world)["schedule"]) == 10


@pytest.mark.parametrize("issue",[TimeoutError, ValueError])
def test_extractor_failure(world,issue):
    def broken(_):
        raise issue("sensitive details")
    store,run,_=world
    doc=turn((store,run,build_graph(store,broken)),key="1",text="AC is noisy")
    assert doc["decision"]["human"] and doc["error"]==issue.__name__
    assert "sensitive" not in str(doc)
    assert len(state(world)["schedule"]) == 10


def test_constraint_rolls_back(world):
    store,run,_=world
    with pytest.raises(IntegrityError), store.db.begin() as c:
        execute(c, "UPDATE schedule SET technician='T1' WHERE campaign=:run AND customer='C02'",run=run)
    assert len(state(world)["schedule"]) == 10


def test_two_callers_race_for_last_free_slot(world):
    assert_last_slot_race(world)


def test_postgres_last_slot_race(connected_world):
    assert_last_slot_race(connected_world)
    store, run, _ = connected_world
    assert store.collection.count_documents({"campaign": run}) == 3
    assert store.collection.count_documents({"campaign": run, "queue": "support"}) == 1


def assert_last_slot_race(world):
    store,run,_=world
    turn(world,key="3",text="AC leaking, near SBI, 5 pm")
    barrier=Barrier(2)
    def sync(text):
        barrier.wait(timeout=10)
        return rules(text)
    graph=build_graph(store,sync)
    def try_slot(customer):
        return turn((store,run,graph),customer,"3","Fridge noisy, near Park, at 5 pm")["decision"]
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(try_slot,["C02","C03"]))
    assert sorted(x["status"] for x in results)==["rescheduled","slot_full"]
    assert next(x for x in results if x["status"]=="slot_full")["human"]
    schedule = state(world)["schedule"]
    assert len({(s["tech_id"], s["slot"]) for s in schedule}) == len(schedule) == 12
    assert {s["slot"] for s in schedule if s["customer"] in ("C02", "C03")} == {"09:00", "17:00"}


def test_time_only_reply_in_model_mode(monkeypatch):
    monkeypatch.setenv("EXTRACTOR", "ollama")
    monkeypatch.setattr("agent.language.model_chain", lambda: pytest.fail("Unexpected model request"))
    assert extract("17:00").preferred_time == "17:00"


def test_outbox_recovers_without_duplicate(world):
    class Sink:
        offline = True
        writes = {}
        def replace_one(self, query, doc, upsert):
            if self.offline:
                raise TimeoutError()
            assert upsert
            self.writes[query["_id"]] = doc
    store,run,_=world
    store.collection=Sink()
    assert turn(world,key="2")["decision"]["status"]=="cancelled"
    assert state(world)["mongo"]=="pending"
    store.collection.offline=False
    store.flush(run)
    store.flush(run)
    assert len(store.collection.writes)==1 and state(world)["mongo"]=="configured"


def test_samples():
    lines=(Path(__file__).parents[1]/"data/training.jsonl").read_text(encoding="utf8").splitlines()
    assert len(lines)==10
    for line in lines:
        sample=json.loads(line)
        assert Details.model_validate(sample["output"]) == rules(sample["input"])


@pytest.mark.parametrize("text,expected",[("5 pm","17:00"),("12 am","00:00"),("शाम ५ बजे","17:00"),("after lunch",None)])
def test_time(text,expected):
    assert exact_time(text)==expected
