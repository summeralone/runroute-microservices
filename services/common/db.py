import os

from sqlalchemy import JSON, Column, MetaData, String, Table, create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert

engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, connect_args={"connect_timeout": 3})
metadata = MetaData()


def documents(name):
    return Table(name, metadata, Column("id", String, primary_key=True),
                 Column("data", JSON, nullable=False))


def seed(table, key, data):
    with engine.begin() as conn:
        conn.execute(insert(table).values(id=key, data=data).on_conflict_do_nothing())


def get(conn, table, key):
    return conn.scalar(select(table.c.data).where(table.c.id == key))


def save(conn, table, key, data):
    stmt = insert(table).values(id=key, data=data)
    conn.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={"data": stmt.excluded.data}))


def lock(conn, namespace, key):
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                 {"key": f"{namespace}:{key}"})


def page(conn, table, paging, *filters):
    number, size = paging
    items = conn.scalars(select(table.c.data).where(*filters).order_by(table.c.id)
                         .offset((number - 1) * size).limit(size)).all()
    total = conn.scalar(select(func.count()).select_from(table).where(*filters))
    return {"items": items, "page": number, "size": size, "total": total}
