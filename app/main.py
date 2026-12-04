from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .agent import run_agent
from .domain import Base, Order, Row, encode, engine_for, parse_orders, rollup

ROOT = Path(__file__).resolve().parents[1]
class CsvInput(BaseModel):
    csv: str = Field(min_length=1,max_length=2_000_000)
class AgentInput(BaseModel):
    question: str = Field(min_length=1,max_length=500)
    start: date | None = None
    end: date | None = None

def validate_dates(start,end):
    if end < start or (end-start).days > 366 or start.year < 2000 or end.year > 2100:
        raise HTTPException(422,"日期必须在 2000–2100 年内，单次最多比较 367 天")

def create_app(url=None):
    engine = engine_for(url)
    @asynccontextmanager
    async def lifespan(_):
        Base.metadata.create_all(engine)
        yield
        engine.dispose()

    api = FastAPI(title="Merchant Growth AI Copilot",lifespan=lifespan)
    @api.get("/api/health")
    def health():
        return {"status":"ok"}

    def save_csv(content):
        try:
            entries = list(parse_orders(content))
        except (ValueError, UnicodeError) as exc:
            raise HTTPException(422,str(exc)) from None
        errors, accepted = [], 0
        with Session(engine) as session:
            for number,item in entries:
                try:
                    order = Order.model_validate(item)
                except ValidationError as exc:
                    errors.append({"record":number,"order_id":item.get("order_id","")[:100],"reason":"; ".join(".".join(map(str,e["loc"]))+": "+e["msg"] for e in exc.errors(include_input=False))})
                    continue
                try:
                    with session.begin_nested():
                        session.add(order.row())
                        session.flush()
                    accepted += 1
                except IntegrityError:
                    errors.append({"record":number,"order_id":order.order_id,"reason":"重复订单编号，未覆盖"})
            session.commit()
        return {"accepted":accepted,"rejected":len(errors),"errors":errors}

    @api.post("/api/import")
    def import_csv(body:CsvInput):
        return save_csv(body.csv)

    @api.post("/api/demo")
    def seed():
        return save_csv((ROOT/"demo"/"orders.csv").read_text(encoding="utf-8"))

    @api.get("/api/orders")
    def orders(start:date|None=None,end:date|None=None,limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0)):
        if start and end:
            validate_dates(start,end)
        filters = []
        if start:
            filters.append(Row.order_date>=start)
        if end:
            filters.append(Row.order_date<=end)
        with Session(engine) as session:
            count = session.scalar(select(func.count()).select_from(Row).where(*filters))
            data = session.scalars(select(Row).where(*filters).order_by(Row.order_date.desc(),Row.order_id).offset(offset).limit(limit))
            return {"total":count,"orders":[encode(r) for r in data]}

    @api.put("/api/orders/{order_id}")
    def replace_order(order_id:str,body:Order):
        if order_id != body.order_id:
            raise HTTPException(422,"订单编号不可修改")
        with Session(engine) as session:
            row=session.get(Row,order_id)
            if row is None:
                raise HTTPException(404,"订单不存在")
            session.merge(body.row())
            session.commit()
            return encode(session.get(Row,order_id))

    @api.get("/api/metrics")
    def metrics(start:date,end:date,dimension:Literal["city","product","date"]="date"):
        validate_dates(start,end)
        with Session(engine) as session:
            return {"total":rollup(session,start,end),"groups":sorted(rollup(session,start,end,dimension),key=lambda r:r["label"])}

    @api.post("/api/agent")
    def agent(body:AgentInput):
        if body.start and body.end:
            validate_dates(body.start,body.end)
        return run_agent(engine,body.question,body.start,body.end)

    dist=ROOT/"frontend"/"dist"
    if dist.is_dir():
        api.mount("/",StaticFiles(directory=dist,html=True),name="frontend")
    return api

app=create_app()
