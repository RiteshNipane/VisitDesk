"""Commands for evaluation, trace collection, and the browser simulator."""
import argparse
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.tracers.run_collector import RunCollectorCallbackHandler
from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import Client, tracing_context

from agent.demo import CASES, batch
from agent.graph import build_graph, handle
from agent.models import Event
from agent.store import Store, Conflict, SCHEDULE


def evaluate(store, graph, output):
    run = store.seed()
    results = []
    for ev, (_, _, expected) in zip(batch(), CASES):
        doc = handle(graph, run, ev)
        outcome = doc["decision"]
        results.append(dict(customer=ev.customer, key=ev.key, message=ev.text, expected=expected,
                            actual=outcome["status"], passed=outcome["status"] == expected,
                            reason=outcome["reason"], human=outcome["human"], response=outcome["reply"],
                            details=doc["details"], steps=doc["steps"]))
    snapshot = store.snapshot(run)
    report = dict(date=snapshot["day"]["visit_date"], campaign=run, extractor=os.getenv("EXTRACTOR","rules"),
                  database=snapshot["sql"], mongo=snapshot["mongo"], results=results,
                  schedule=snapshot["schedule"], waiting=snapshot["waiting"])
    output.mkdir(exist_ok=True, parents=True)
    (output / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print("Campaign", run, "•", report["extractor"], report["database"], report["mongo"])
    for r in results:
        print(r["customer"], "PASS" if r["passed"] else "FAIL", r["actual"], r["reason"])
    if not all(x["passed"] for x in results):
        raise SystemExit(1)


def traces(store, graph, output, online):
    if online and not os.getenv("LANGSMITH_API_KEY"):
        raise SystemExit("Set LANGSMITH_API_KEY in .env for hosted traces.")
    output.mkdir(exist_ok=True, parents=True)
    run = store.seed()
    project = os.getenv("LANGSMITH_PROJECT", "visitdesk")
    # The second run deliberately reuses an event ID with different input.
    successful = Event(customer="C10", key="1", text="AC leaking, near Rose Park, at 5 pm", event_id="trace-1")
    rejected = successful.model_copy(update={"key":"2", "text":""})
    client = Client() if online else None
    with tracing_context(enabled=online, project_name=project, client=client):
        for label, ev in [("confirmed", successful), ("conflict", rejected)]:
            collector = RunCollectorCallbackHandler()
            try:
                result = handle(graph, run, ev, callbacks=[collector], run_name=f"VisitDesk {label}")
            except Conflict:
                if label != "conflict":
                    raise
            else:
                if label != "confirmed" or result["decision"]["status"] != "confirmed":
                    raise RuntimeError("Unexpected trace outcome. Check model availability.")
            root = collector.traced_runs[0]
            # Retain LangSmith RunTree spans, omitting environment metadata and stack paths.
            def span(node):
                return dict(id=str(node.id), name=node.name, type=node.run_type,
                            start=node.start_time.isoformat(), end=node.end_time.isoformat(),
                            error=node.error.split("Traceback")[0].strip()[:200] if node.error else None,
                            children=[span(child) for child in node.child_runs])
            record = dict(hosted=online, event=ev.model_dump(), root=span(root),
                          outcome=result["decision"] if label == "confirmed" else "Conflict: event ID reused")
            if online:
                wait_for_all_tracers()
                client.flush(timeout=15)
                for attempt in range(5):
                    try:
                        saved = client.read_run(root.id)
                        break
                    except Exception:
                        if attempt == 4:
                            raise
                        time.sleep(2)
                if bool(saved.error) != (label == "conflict"):
                    raise RuntimeError("Hosted trace status does not match the local run.")
                record["url"] = client.get_run_url(run=saved, project_name=project)
                print("Private run. Review before sharing:", record["url"])
            (output / f"{label}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf8")
            print(label, root.id, "error" if root.error else "success")


def main():
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["web","evaluate","traces","flush","inspect"], nargs="?", default="web")
    parser.add_argument("--online", action="store_true", help="Upload the two mock runs to LangSmith")
    parser.add_argument("--campaign")
    parser.add_argument("--output", type=Path, default=Path(".working"))
    parser.add_argument("--port", type=int, default=5050)
    args = parser.parse_args()
    store = Store.configured()
    graph = build_graph(store)
    if args.command == "evaluate":
        evaluate(store, graph, args.output)
    elif args.command == "traces":
        traces(store, graph, args.output, args.online)
    elif args.command == "web":
        from agent.web import make_app
        make_app(store, graph).run(host="127.0.0.1", port=args.port, debug=False)
    else:
        if not args.campaign or store.collection is None:
            parser.error("Set MONGO_URI and --campaign <id>.")
        if args.command == "flush":
            store.flush(args.campaign)
        snap = store.snapshot(args.campaign)
        query = {"campaign": args.campaign, "decision.human": True}
        projection = {"customer": 1, "decision.reason": 1}
        evidence = {
            "campaign": args.campaign,
            snap["sql"]: {"query": SCHEDULE, "parameters": {"run": args.campaign},
                          "rows": snap["schedule"]},
            "mongodb": {
                "collection": store.collection.full_name,
                "sample": store.collection.find_one({"campaign": args.campaign}, sort=[("revision", 1)]),
                "filter": query,
                "projection": projection,
                "matches": list(store.collection.find(query, projection).sort("customer", 1)),
            },
        }
        payload = json.dumps(evidence, ensure_ascii=False, indent=2)
        if args.command == "inspect":
            args.output.mkdir(exist_ok=True, parents=True)
            (args.output / "database-evidence.json").write_text(payload + "\n", encoding="utf8")
        print(payload)
        print("Delivery:", snap["mongo"])


if __name__ == "__main__":
    main()
