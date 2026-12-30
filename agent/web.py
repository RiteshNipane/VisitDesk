"""Loopback-only simulator. A fresh campaign is a new namespace, never a reset of other data."""
import os
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from .demo import batch
from .graph import handle
from .models import Event, MENU, SLOTS, TECHS
from .store import Conflict, SCHEMA, SCHEDULE


def make_app(store, graph):
    root = Path(__file__).resolve().parents[1]
    app = Flask(__name__, template_folder=str(root / "templates"), static_folder=str(root / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 8192

    @app.errorhandler(Conflict)
    def conflict(err):
        return jsonify(error=str(err)), 409

    @app.errorhandler(LookupError)
    def missing(err):
        return jsonify(error="Unknown campaign. Start a new day."), 404

    @app.errorhandler(ValidationError)
    def invalid(err):
        return jsonify(error="Check your key and message. Use 800 characters or fewer."), 422

    @app.errorhandler(SQLAlchemyError)
    def database(err):
        return jsonify(error="Could not verify the write. Refresh and retry with the same event ID."), 503

    @app.before_request
    def require_json():
        if request.method == "POST" and not request.is_json:
            return jsonify(error="JSON required"), 415

    @app.get("/")
    def index():
        return render_template("index.html", menu=MENU, techs=TECHS, slots=SLOTS,
                               schema=SCHEMA, query=SCHEDULE, mode=os.getenv("EXTRACTOR", "rules"))

    @app.post("/api/days")
    def create():
        return jsonify(store.snapshot(store.seed())), 201

    @app.get("/api/days/<run>")
    def read(run):
        return jsonify(store.snapshot(run))

    @app.post("/api/days/<run>/turn")
    def turn(run):
        ev = Event.model_validate(request.get_json())
        doc = handle(graph, run, ev)
        return jsonify(result=doc, state=store.snapshot(run))

    @app.post("/api/days/<run>/batch")
    def process(run):
        snap = store.snapshot(run)
        if any(d["event"]["event_id"] != f"demo-{i:02}"
               for i, d in enumerate(reversed(snap["documents"]), 1)):
            raise Conflict("Start a fresh day before running the scripted batch.")
        for ev in batch():
            handle(graph, run, ev)
        return jsonify(store.snapshot(run))

    @app.get("/api/days/<run>/evidence")
    def evidence(run):
        snap = store.snapshot(run)
        query = {"campaign": run, "decision.human": True}
        if store.collection is None:
            return jsonify(source="Local SQL outbox", sample=next(iter(snap["documents"]),None),
                           matches=[d["customer"] for d in snap["documents"] if d["decision"]["human"]])
        try:
            return jsonify(source="MongoDB · visitdesk.calls",
                           sample=store.collection.find_one({"campaign":run},sort=[("revision",-1)]),
                           matches=[d["customer"] for d in store.collection.find(query)])
        except Exception:
            return jsonify(error="MongoDB unavailable. Check pending delivery."), 503

    return app
