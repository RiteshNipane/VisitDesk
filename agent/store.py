"""One campaign is one isolated mock service day. All changes share one SQL commit."""
from datetime import datetime
import json
import logging
import os
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text, event

from .models import Decision, IST, NAMES, SLOTS, TECHS, tomorrow

SCHEDULE = """SELECT c.visit_date, t.name AS technician, s.technician AS tech_id,
       s.slot, s.customer, u.name, v.status, v.reason
FROM schedule s
JOIN campaigns c ON c.id=s.campaign
JOIN technicians t ON t.campaign=s.campaign AND t.id=s.technician
JOIN customers u ON u.campaign=s.campaign AND u.id=s.customer
JOIN visits v ON v.campaign=s.campaign AND v.customer=s.customer
WHERE s.campaign=:run
ORDER BY s.technician, s.slot"""
SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf8")


class Conflict(Exception):
    """A previous event already advanced this visit."""


def rows(c, sql, **p):
    return [dict(x) for x in c.execute(text(sql), p).mappings()]


def execute(c, sql, **p):
    return c.execute(text(sql), p)


class Store:
    def __init__(self, url=None, mongo_uri=None):
        self.db = create_engine(url or "sqlite:///demo.sqlite", pool_pre_ping=True)
        if self.db.dialect.name == "sqlite":
            @event.listens_for(self.db, "connect")
            def sqlite_settings(db, _):
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA busy_timeout=10000")
        with self.db.begin() as c:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    execute(c, statement)
        self.collection = None
        if mongo_uri:
            from pymongo import MongoClient
            client = MongoClient(mongo_uri, serverSelectionTimeoutMS=2000, socketTimeoutMS=4000)
            self.collection = client.visitdesk.calls

    @classmethod
    def configured(cls):
        return cls(os.getenv("DATABASE_URL"), os.getenv("MONGO_URI"))

    def seed(self):
        run = uuid4().hex
        with self.db.begin() as c:
            execute(c, "INSERT INTO campaigns(id,visit_date) VALUES (:run,:date)", run=run, date=tomorrow())
            for i, name in enumerate(TECHS, 1):
                execute(c, "INSERT INTO technicians VALUES (:run,:t,:name)", run=run, t=f"T{i}", name=name)
            for i, name in enumerate(NAMES):
                p = dict(run=run, cid=f"C{i+1:02}")
                execute(c, "INSERT INTO customers(campaign,id,name) VALUES (:run,:cid,:name)", **p, name=name)
                if i >= 10:
                    execute(c, "INSERT INTO waiting_list VALUES (:run,:cid,:n)", **p, n=i-9)
                    continue
                execute(c, "INSERT INTO visits VALUES (:run,:cid,'booked','Awaiting confirmation',0)", **p)
                execute(c, "INSERT INTO schedule VALUES (:run,:cid,:tech,:slot)", **p,
                        tech=f"T{i%3+1}", slot=SLOTS[i//3])
        return run

    def snapshot(self, run):
        with self.db.begin() as c:
            days = rows(c, "SELECT * FROM campaigns WHERE id=:run", run=run)
            if not days:
                raise LookupError("Unknown campaign")
            docs = rows(c, """SELECT payload, delivered FROM outbox
                JOIN responses USING(campaign,event_id)
                WHERE campaign=:run ORDER BY revision DESC""", run=run)
            return dict(day=days[0], schedule=rows(c, SCHEDULE, run=run),
                        waiting=rows(c, """SELECT w.customer, u.name FROM waiting_list w JOIN customers u
                          ON w.campaign=u.campaign AND w.customer=u.id
                          WHERE w.campaign=:run ORDER BY position""", run=run),
                        visits=rows(c, """SELECT v.customer,u.name,v.status,v.reason,v.version,u.do_not_call
                          FROM visits v JOIN customers u ON u.id=v.customer AND u.campaign=v.campaign
                          WHERE v.campaign=:run ORDER BY v.customer""", run=run),
                        documents=[json.loads(x["payload"]) for x in docs],
                        sql=self.db.dialect.name,
                        mongo="off" if self.collection is None else
                              ("pending" if any(not d["delivered"] for d in docs) else "configured"))

    def previous(self, run, ev):
        with self.db.begin() as c:
            result = self._duplicate(c, run, ev)
            if result:
                return result, None
            data = rows(c, """SELECT v.*,u.do_not_call FROM visits v JOIN customers u
                ON u.campaign=v.campaign AND u.id=v.customer WHERE v.campaign=:run AND customer=:cid""",
                        run=run, cid=ev.customer)
            if not data:
                raise LookupError("Visit missing")
            visit = data[0]
            previous = rows(c, """SELECT payload FROM responses JOIN outbox USING(campaign,event_id)
                WHERE campaign=:run AND customer=:cid ORDER BY revision DESC LIMIT 1""", run=run, cid=ev.customer)
            visit["last"] = json.loads(previous[0]["payload"]) if previous else {}
            return None, visit

    @staticmethod
    def _duplicate(c, run, ev):
        payload = execute(c, "SELECT payload FROM outbox WHERE campaign=:run AND event_id=:id",
                          run=run, id=ev.event_id).scalar()
        if payload:
            saved = json.loads(payload)
            if saved["event"] != ev.model_dump():
                raise Conflict("Event ID was reused with different input")
            return saved

    @staticmethod
    def _promote(c, run, booking):
        """All four mock customers have pre-authorized any freed appointment."""
        cid = execute(c, """SELECT customer FROM waiting_list WHERE campaign=:run
                          ORDER BY position LIMIT 1""", run=run).scalar()
        if cid is None:
            return None
        p = dict(run=run, cid=cid)
        execute(c, "DELETE FROM waiting_list WHERE campaign=:run AND customer=:cid", **p)
        execute(c, """INSERT INTO visits VALUES (:run,:cid,'promoted',
                'First pre-approved customer in the queue',0)""", **p)
        execute(c, "INSERT INTO schedule VALUES (:run,:cid,:tech,:slot)", **p,
                tech=booking["technician"], slot=booking["slot"])
        return cid

    def _allocate(self, c, run, ev, choice, details):
        p = dict(run=run, cid=ev.customer)
        old = rows(c, "SELECT * FROM schedule WHERE campaign=:run AND customer=:cid", **p)[0]
        if choice.status == "cancelled":
            execute(c, "DELETE FROM schedule WHERE campaign=:run AND customer=:cid", **p)
            choice.promoted = self._promote(c, run, old)
        elif choice.status == "opt_out":
            execute(c, "UPDATE customers SET do_not_call=TRUE WHERE campaign=:run AND id=:cid", **p)
        elif choice.status == "allocate":
            existing = rows(c, "SELECT * FROM schedule WHERE campaign=:run", run=run)
            occupied = {(x["technician"], x["slot"]) for x in existing}
            techs = sorted((f"T{i}" for i in range(1, 4)),
                           key=lambda t: sum(tech == t for tech, _ in occupied))
            free = {s: [t for t in techs if (t,s) not in occupied] for s in SLOTS}
            target = details["preferred_time"]
            if target == old["slot"]:
                choice = Decision(status="confirmed", technician=old["technician"], slot=target,
                                  reason="Requested time matches the reserved slot.",
                                  reply=f"Your visit is confirmed for {target} tomorrow.")
            elif not free.get(target):
                slots = [s for s in SLOTS if free[s]]
                suggestions = ", ".join(slots) or "none"
                choice = Decision(status="slot_full", alternatives=slots, human=not slots,
                                  reason=f"{target} unavailable. Original reservation retained.",
                                  reply=f"That time is unavailable. Open times: {suggestions}. "
                                  + ("Which suits you?" if slots else "A person will help."))
            else:
                tech = free[target][0]
                execute(c, """UPDATE schedule SET technician=:tech, slot=:slot
                            WHERE campaign=:run AND customer=:cid""", **p, tech=tech, slot=target)
                choice = Decision(status="rescheduled", technician=tech, slot=target,
                                  reason=f"{tech} has capacity at the requested time.",
                                  reply=f"Your visit has moved to {target} tomorrow.",
                                  promoted=self._promote(c, run, old))
        if choice.promoted:
            choice.reason += f" {choice.promoted} took the freed slot from the queue."
        return choice

    def commit(self, run, ev, visit, choice, context):
        with self.db.begin() as c:
            # Serialize writes for this small day, including two requests for one free slot.
            execute(c, "UPDATE campaigns SET revision=revision+1 WHERE id=:run", run=run)
            saved = self._duplicate(c, run, ev)
            if saved:
                execute(c, "UPDATE campaigns SET revision=revision-1 WHERE id=:run", run=run)
                return saved
            p = dict(run=run, cid=ev.customer)
            version = execute(c, "SELECT version FROM visits WHERE campaign=:run AND customer=:cid", **p).scalar()
            if version != visit["version"]:
                raise Conflict("Visit changed while processing. Refresh before retrying.")
            choice = self._allocate(c, run, ev, choice, context["details"])
            execute(c, """UPDATE visits SET version=version+1,status=:status,reason=:reason
                        WHERE campaign=:run AND customer=:cid""", **p, status=choice.status, reason=choice.reason)
            revision = execute(c, "SELECT revision FROM campaigns WHERE id=:run", run=run).scalar_one()
            execute(c, "INSERT INTO responses VALUES (:run,:id,:cid,:key,:reply,:status,:rev)", **p,
                    id=ev.event_id, key=ev.key, reply=ev.text, status=choice.status, rev=revision)
            if choice.human and "queue" not in context:
                context["queue"] = "support"
            context["transcript"].append({"agent": choice.reply})
            doc = dict(_id=f"{run}:{ev.event_id}", campaign=run, customer=ev.customer, revision=revision,
                       timestamp=datetime.now(IST).isoformat(), event=ev.model_dump(),
                       decision=choice.model_dump(), **context)
            execute(c, "INSERT INTO outbox(campaign,event_id,payload) VALUES (:run,:id,:payload)",
                    run=run, id=ev.event_id, payload=json.dumps(doc, ensure_ascii=False))
        self.flush(run)
        return doc

    def flush(self, run):
        """Mongo outages never undo confirmed SQL reservations. Replay with the same _id."""
        if self.collection is None:
            return
        with self.db.begin() as c:
            pending = rows(c, "SELECT * FROM outbox WHERE campaign=:run AND NOT delivered", run=run)
        for item in pending:
            doc = json.loads(item["payload"])
            try:
                self.collection.replace_one({"_id": doc["_id"]}, doc, upsert=True)
            except Exception as exc:
                logging.warning("Document pending retry (%s)", type(exc).__name__)
                return
            with self.db.begin() as c:
                execute(c, "UPDATE outbox SET delivered=TRUE WHERE campaign=:run AND event_id=:id",
                        run=run, id=item["event_id"])
