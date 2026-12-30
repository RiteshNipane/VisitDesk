from agent.demo import batch, CASES
from agent.graph import handle
from agent.web import make_app


def test_browser_api(world):
    store, run, graph = world
    client = make_app(store, graph).test_client()
    assert client.get("/").status_code == 200
    assert client.post("/api/days", json={}).status_code == 201
    url = "/api/days/" + run
    assert client.post(url+"/turn", json={"customer":"C33"}).status_code == 422
    assert client.post(url+"/turn", data="bad").status_code == 415
    assert client.post(url+"/batch",json={}).json["day"]["revision"] == 10
    assert len(client.get(url).json["waiting"]) == 3
    assert sorted(client.get(url+"/evidence").json["matches"]) == ["C06","C07"]
    assert client.post(url+"/turn",json={"customer":"C08","key":"1"}).status_code == 409


def test_live_databases(connected_world):
    store, run, graph = connected_world
    for ev, (_, _, expected) in zip(batch(), CASES, strict=True):
        result = handle(graph, run, ev)
        assert result["decision"]["status"] == expected
        assert handle(graph, run, ev) == result
        assert store.collection.find_one({"_id": result["_id"]}) == result
    snap = store.snapshot(run)
    assert snap["day"]["revision"] == len(snap["schedule"]) == 10
    assert {v["customer"] for v in snap["schedule"] if v["status"] == "promoted"} == {"C11"}
    assert snap["mongo"] == "configured"
    assert store.collection.count_documents({"campaign":run}) == 10
    matches = store.collection.find({"campaign":run,"decision.human":True})
    assert {d["customer"] for d in matches} == {"C06","C07"}
