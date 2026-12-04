"""Data contract and SQL operations; no model-generated SQL."""
import csv
import io
import os
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated

import pandas as pd
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import Date, BigInteger, Integer, String, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class Row(Base):
    __tablename__ = "orders"
    order_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    order_date: Mapped[date] = mapped_column(Date, index=True)
    city: Mapped[str] = mapped_column(String(100))
    product: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_cents: Mapped[int] = mapped_column(BigInteger)
    refund_cents: Mapped[int] = mapped_column(BigInteger)

def money(value):
    try:
        d = Decimal(str(value))
        if not d.is_finite() or not 0 <= d <= 100000000 or d * 100 != int(d * 100):
            raise ValueError()
        return int(d * 100)
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError("金额必须为非负数字，最多两位小数") from None

Text = Annotated[str, Field(min_length=1, max_length=100)]
class Order(BaseModel):
    order_id: Text
    order_date: date
    city: Text
    product: Text
    quantity: int = Field(gt=0, le=100000)
    unit_price: str
    refund_amount: str
    @field_validator("order_id", "city", "product", mode="before")
    @classmethod
    def strip(cls, value):
        return value.strip() if isinstance(value, str) else value
    @model_validator(mode="after")
    def validate_amounts(self):
        if money(self.refund_amount) > money(self.unit_price) * self.quantity:
            raise ValueError("退款不得超过订单原金额")
        return self
    def row(self):
        return Row(**self.model_dump(exclude={"unit_price", "refund_amount"}), unit_cents=money(self.unit_price), refund_cents=money(self.refund_amount))

def encode(row):
    return {**{k:getattr(row,k) for k in ("order_id","order_date","city","product","quantity")},
            "unit_price":f"{Decimal(row.unit_cents)/100:.2f}", "refund_amount":f"{Decimal(row.refund_cents)/100:.2f}"}

FIELDS = tuple(Order.model_fields)
def parse_orders(content):
    if len(content.encode("utf-8")) > 2_000_000:
        raise ValueError("CSV 超过 2 MB")
    decoded = content.removeprefix("\ufeff")
    try:
        reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
        header = next(reader, [])
        if len(header) != len(set(header)) or set(FIELDS) - set(header):
            raise ValueError("CSV 表头重复或缺少必要字段")
        rows = []
        for record in reader:
            if not record:
                continue
            if len(record) != len(header):
                raise ValueError("CSV 记录的列数与表头不一致")
            if len(rows) == 5000:
                raise ValueError("单次最多导入 5000 行")
            rows.append(record)
    except csv.Error as ex:
        raise ValueError("CSV 格式有误") from ex
    frame = pd.DataFrame(rows, columns=header, dtype=str)
    yield from enumerate(frame[list(FIELDS)].to_dict("records"), start=1)

net_expr = Row.quantity*Row.unit_cents-Row.refund_cents
def rollup(session, start, end, dimension=None):
    cols = [func.count(Row.order_id).label("orders"), func.coalesce(func.sum(net_expr),0).label("net_cents"),
            func.coalesce(func.sum(Row.refund_cents),0).label("refund_cents")]
    group = {"city": Row.city, "product": Row.product, "date": Row.order_date}.get(dimension)
    query = select(group.label("label"),*cols).group_by(group) if group is not None else select(*cols)
    rows = session.execute(query.where(Row.order_date.between(start,end))).mappings()
    def normalize(row):
        # PostgreSQL SUM(bigint) returns NUMERIC; SQLite returns an integer.
        return {key: int(value) if key in ("orders","net_cents","refund_cents") else value
                for key,value in row.items()}
    return [normalize(row) for row in rows] if group is not None else normalize(rows.one())

def engine_for(url=None):
    target = url or os.getenv("DATABASE_URL","sqlite:///./merchant.db")
    return create_engine(target, connect_args={"check_same_thread": False} if target.startswith("sqlite:") else {})
