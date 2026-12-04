import os
from pathlib import Path
import pytest
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.main import create_app
from app.domain import engine_for

@pytest.fixture
def client(tmp_path,monkeypatch):
    for key in ("LLM_API_KEY","LLM_BASE_URL","LLM_MODEL","LLM_EMBEDDING_MODEL"):
        monkeypatch.delenv(key,raising=False)
    url=os.getenv("TEST_DATABASE_URL",f"sqlite:///{tmp_path}/test.db")
    if os.getenv("TEST_DATABASE_URL"):
        # Test DSN must point to a disposable database; use an isolated schema per case.
        import uuid
        from sqlalchemy.engine import make_url
        schema="test_"+uuid.uuid4().hex
        engine=engine_for(url)
        with engine.begin() as conn:
            conn.execute(text(f"CREATE SCHEMA {schema}"))
        url=make_url(url).update_query_dict({"options":f"-csearch_path={schema}"}).render_as_string(hide_password=False)
        try:
            with TestClient(create_app(url)) as test:
                yield test
        finally:
            with engine.begin() as conn:
                conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            engine.dispose()
    else:
        with TestClient(create_app(url)) as test:
            yield test

def ask(client,question="本周净销售额为什么下降？",start="2026-11-23",end="2026-11-29"):
    return client.post("/api/agent",json={"question":question,"start":start,"end":end})

def test_import_and_idempotence(client):
    first=client.post("/api/demo").json()
    assert (first["accepted"],first["rejected"]) == (6,2)
    assert "city" in first["errors"][0]["reason"]
    assert "重复" in first["errors"][1]["reason"]
    second=client.post("/api/demo").json()
    assert (second["accepted"],second["rejected"]) == (0,8)

def test_csv_header(client):
    assert client.post("/api/import",json={"csv":"x,y\n1,2"}).status_code==422

def test_refund_total_and_drivers(client):
    client.post("/api/demo")
    response=ask(client)
    assert response.status_code==200
    data=response.json()
    assert data["mode"]=="deterministic"
    evidence=data["evidence"]
    assert evidence["current"] == {"orders":3,"net_cents":98000,"refund_cents":20000}
    assert evidence["previous"]["net_cents"]==120000
    assert evidence["delta_cents"]==-22000
    assert evidence["drivers"]["city"][0]["label"]=="武汉"
    assert sum(x["delta_cents"] for x in evidence["drivers"]["product"])==-22000
    assert "compare_adjacent_windows" in data["tools"]

def test_metric_filters_and_paging(client):
    client.post("/api/demo")
    data=client.get("/api/metrics?start=2026-11-23&end=2026-11-29&dimension=product").json()
    assert len(data["groups"])==3 and data["total"]["net_cents"]==98000
    data=client.get("/api/orders?limit=2&offset=2").json()
    assert data["total"]==6 and len(data["orders"])==2

def test_edit_order(client):
    client.post("/api/demo")
    row=client.get("/api/orders").json()["orders"][0]
    response=client.put("/api/orders/"+row["order_id"],json={**row,"quantity":3})
    assert response.status_code==200
    assert response.json()["quantity"]==3

def test_insufficient_and_required_windows(client):
    client.post("/api/demo")
    data=ask(client,start="2026-11-16",end="2026-11-22").json()
    assert data["status"]=="insufficient_data"
    assert "delta_cents" not in data["evidence"]
    assert ask(client,start=None,end=None).json()["status"]=="need_dates"
    assert ask(client,start="2026-11-29",end="2026-11-23").status_code==422

def test_retrieval_and_scope(client):
    data=ask(client,"净销售额口径是什么？",None,None).json()
    assert data["citations"][0]["id"]=="metric-net"
    assert "退款" in data["summary"]
    assert ask(client,"写一首诗",None,None).json()["status"]=="unsupported"

def test_optional_model_contract_and_fallback(client,monkeypatch):
    client.post("/api/demo")
    for key,value in {"LLM_BASE_URL":"https://example.test/v1","LLM_API_KEY":"dummy","LLM_MODEL":"test"}.items():
        monkeypatch.setenv(key,value)
    def fake(url,**kwargs):
        assert url.endswith("/chat/completions") and kwargs["headers"]["Authorization"]=="Bearer dummy"
        assert "98000" in kwargs["json"]["messages"][1]["content"]
        return httpx.Response(200,json={"choices":[{"message":{"content":"建议按城市检查退款变化。"}}]},request=httpx.Request("POST",url))
    monkeypatch.setattr("app.agent.httpx.post",fake)
    result=ask(client).json()
    assert result["mode"]=="model_augmented" and result["model_note"]
    assert result["evidence"]["delta_cents"]==-22000
    def fail(*args,**kwargs):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr("app.agent.httpx.post",fail)
    result=ask(client).json()
    assert result["mode"]=="deterministic_fallback" and result["evidence"]["delta_cents"]==-22000

def test_embedding_ranking_keeps_lexical_matches(client,monkeypatch):
    for key,value in {"LLM_BASE_URL":"https://example.test/v1","LLM_API_KEY":"dummy","LLM_EMBEDDING_MODEL":"embedding-test"}.items():
        monkeypatch.setenv(key,value)
    def fake(url,**kwargs):
        assert url.endswith("/embeddings")
        return httpx.Response(200,json={"data":[{"index":i,"embedding":v} for i,v in enumerate([[1,0],[1,0],[0,1],[0,1]])]},request=httpx.Request("POST",url))
    monkeypatch.setattr("app.agent.httpx.post",fake)
    result=ask(client,"净销售额口径是什么？",None,None).json()
    assert result["citations"][0]["id"]=="metric-net"

def test_malformed_csv_does_not_silently_drop_columns(client):
    malformed="order_id,order_date,city,product,quantity,unit_price,refund_amount\nA1,2026-11-26,武汉,茶饮,1,10,0,EXTRA"
    assert client.post("/api/import",json={"csv":malformed}).status_code==422
    assert client.get("/api/orders").json()["total"]==0
