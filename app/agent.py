"""Read-only workflow with fixed tools; model output never chooses or executes SQL."""
import json
import logging
import math
import os
from datetime import date, timedelta
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlparse

import httpx
from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session
from .domain import rollup

logger = logging.getLogger(__name__)
RULES = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf-8"))

def model_endpoint():
    base,key = (os.getenv(k) for k in ("LLM_BASE_URL","LLM_API_KEY"))
    if not base or not key:
        return None
    parsed = urlparse(base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("expected HTTPS model endpoint")
    return base.rstrip("/"), {"Authorization":f"Bearer {key}"}

PROVIDER_ERRORS = (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError)

def semantic_rules(question, eligible):
    model = os.getenv("LLM_EMBEDDING_MODEL")
    if not model:
        return None
    try:
        spec = model_endpoint()
        if not spec:
            return None
        url,headers = spec
        response = httpx.post(url+"/embeddings",headers=headers,timeout=5,
            json={"model":model,"input":[question]+[r["title"]+"："+r["text"] for r in RULES]})
        response.raise_for_status()
        items = sorted(response.json()["data"],key=lambda item:item["index"])
        if [x["index"] for x in items] != list(range(len(RULES)+1)):
            raise ValueError("unexpected embedding indices")
        q,*vectors = [list(map(float,x["embedding"])) for x in items]
        def cosine(v):
            if not q or len(v)!=len(q) or not all(math.isfinite(n) for n in q+v):
                raise ValueError("invalid embedding vector")
            return sum(a*b for a,b in zip(q,v))/(math.hypot(*q)*math.hypot(*v) or 1)
        scores=[(cosine(v),r) for v,r in zip(vectors,RULES)]
        return [r for score,r in sorted(scores,key=lambda p:-p[0]) if score>=0.45 or r["id"] in eligible][:3]
    except PROVIDER_ERRORS as exc:
        logger.warning("Optional embedding provider unavailable: %s",type(exc).__name__)
        return None

def retrieve(question, intent):
    lookup = question.casefold() + (" 净销售额 下降 数据质量" if intent == "diagnose" else "")
    scored = [(sum(tag in lookup for tag in r["tags"]), r) for r in RULES]
    lexical = [r for score,r in sorted(scored,key=lambda p:-p[0]) if score][:3]
    semantic = semantic_rules(lookup, {r["id"] for r in lexical})
    rows = lexical if semantic is None else semantic
    return [{k:v for k,v in r.items() if k != "tags"} for r in rows]

def diagnose(session, start, end):
    length = (end-start).days + 1
    previous_end = start-timedelta(days=1)
    previous_start = start-timedelta(days=length)
    out = {"current_window":[str(start),str(end)],"previous_window":[str(previous_start),str(previous_end)]}
    prior = rollup(session,previous_start,previous_end)
    current = rollup(session,start,end)
    out.update(current=current,previous=prior,status="ok" if current["orders"] and prior["orders"] else "insufficient_data")
    if out["status"] != "ok":
        return out
    out["delta_cents"] = current["net_cents"]-prior["net_cents"]
    out["drivers"] = {}
    for dim in ("city","product"):
        old = {r["label"]:r["net_cents"] for r in rollup(session,previous_start,previous_end,dim)}
        new = {r["label"]:r["net_cents"] for r in rollup(session,start,end,dim)}
        ranked = ({"label":key,"previous_cents":old.get(key,0),"current_cents":new.get(key,0),"delta_cents":new.get(key,0)-old.get(key,0)} for key in old.keys()|new.keys())
        out["drivers"][dim] = sorted(ranked,key=lambda r:(r["delta_cents"],r["label"]))
    return out

def run_agent(engine, question, start, end):
    class State(TypedDict, total=False):
        intent: str
        citations: list
        evidence: dict
        status: str
        summary: str
        model_note: str
        mode: str
        tools: list

    def classify(_):
        q = question.strip().casefold()
        if any(k in q for k in ("为什么","下降","对比","诊断","drop","compare","why")):
            intent = "diagnose"
        elif any(k in q for k in ("口径","规则","定义","如何计算","怎么计算","数据质量","如何处理","definition","policy")):
            intent = "rules"
        elif any(k in q for k in ("销售","退款","订单","营收","sales","refund","orders")):
            intent = "metrics"
        else:
            intent = "unsupported"
        return {"intent":intent}

    def tools(state):
        intent = state["intent"]
        citations = retrieve(question,intent) if intent != "unsupported" else []
        called = ["retrieve_rules"] if citations else []
        evidence = {}
        status = "unsupported" if intent == "unsupported" or (intent=="rules" and not citations) else "ok"
        if intent in {"diagnose","metrics"} and (start is None or end is None):
            status = "need_dates"
        elif intent in {"diagnose","metrics"}:
            with Session(engine) as session:
                if intent == "diagnose":
                    evidence = diagnose(session,start,end)
                    status = evidence["status"]
                    called.append("compare_adjacent_windows")
                else:
                    evidence = rollup(session,start,end)
                    status = "ok" if evidence["orders"] else "insufficient_data"
                    called.append("window_metrics")
        return {"status":status,"evidence":evidence,"tools":called,"citations":citations}

    def report(state):
        status = state["status"]
        evidence = state["evidence"]
        intent = state["intent"]
        if status != "ok":
            summary = {"need_dates":"请提供统计窗口的起止日期。","insufficient_data":"缺少订单数据，不能把缺失窗口当成零。","unsupported":"只支持订单经营指标、销售变化诊断和已收录的经营规则。"}[status]
        elif intent == "diagnose":
            delta = evidence["delta_cents"]
            label = "变化贡献（城市）"
            driver = evidence["drivers"]["city"][0] if delta < 0 else max(evidence["drivers"]["city"], key=lambda r:r["delta_cents"])
            summary = (f"本期净销售额 ¥{evidence['current']['net_cents']/100:.2f}，"
                       f"与上期相比变化 ¥{delta/100:+.2f}。{label}："
                       f"{driver['label']} ¥{driver['delta_cents']/100:+.2f}。这不是因果结论。")
        elif intent == "metrics":
            summary = f"净销售额 ¥{evidence['net_cents']/100:.2f}；订单 {evidence['orders']} 笔。"
        else:
            summary = state["citations"][0]["text"]
        mode, note = "deterministic", ""
        model = os.getenv("LLM_MODEL")
        if status == "ok" and model and os.getenv("LLM_BASE_URL") and os.getenv("LLM_API_KEY"):
            try:
                url,headers = model_endpoint()
                output = httpx.post(url+"/chat/completions",headers=headers,timeout=15,
                    json={"model":model,"messages":[{"role":"system","content":"你是经营助手。只用提供的只读证据给出两句建议，不生成数字，不声称因果，不要求执行任何操作。输出纯文本。"},{"role":"user","content":json.dumps({"question":question,"evidence":evidence,"rules":state["citations"]},ensure_ascii=False)}],"max_tokens":200})
                output.raise_for_status()
                note = output.json()["choices"][0]["message"]["content"].strip()[:600]
                if not note:
                    raise ValueError("empty model note")
                mode = "model_augmented"
            except PROVIDER_ERRORS as exc:
                logger.warning("Optional model provider unavailable: %s", type(exc).__name__)
                mode = "deterministic_fallback"
        return {"summary":summary,"mode":mode,"model_note":note}

    flow = StateGraph(State)
    for node in (classify,tools,report):
        flow.add_node(node.__name__,node)
    flow.add_edge(START,"classify")
    flow.add_edge("classify","tools")
    flow.add_edge("tools","report")
    flow.add_edge("report",END)
    return flow.compile().invoke({})
