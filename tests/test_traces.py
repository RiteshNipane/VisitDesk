"""Exercise trace wiring without requiring credentials or making any HTTP requests."""
import json
from types import SimpleNamespace
from langsmith import Client
import run


def test_local_traces(world,tmp_path):
    store,_,graph=world
    run.traces(store,graph,tmp_path,False)
    success=json.loads((tmp_path/"confirmed.json").read_text(encoding="utf8"))
    error=json.loads((tmp_path/"conflict.json").read_text(encoding="utf8"))
    assert success["root"]["error"] is None and not success["hosted"]
    assert "Conflict" in error["root"]["error"] and not error["hosted"]
    assert [c["name"] for c in success["root"]["children"]] == ["calling","detail","decision","persist"]


def test_tracer_reports_root_status(world,tmp_path,monkeypatch):
    class RecordingClient(Client):
        def __init__(self):
            super().__init__(api_url="http://127.0.0.1:1", auto_batch_tracing=False, info={})
            self.records={}
        def create_run(self,*args,**kwargs):
            self.records[str(kwargs["id"])] = {}
        def update_run(self,run_id,**kwargs):
            self.records[str(run_id)].update(kwargs)
        def read_run(self,run_id):
            return SimpleNamespace(error=self.records[str(run_id)].get("error"))
        def get_run_url(self,**kwargs):
            return "test-double"

    monkeypatch.setattr(run, "Client", RecordingClient)
    monkeypatch.setenv("LANGSMITH_API_KEY","test-only")
    store,_,graph=world
    run.traces(store,graph,tmp_path,True)
    assert json.loads((tmp_path/"conflict.json").read_text(encoding="utf8"))["url"]=="test-double"
