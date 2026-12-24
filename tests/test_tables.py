from lens.arch import build
from lens.flow.sql import sql_tables

PG = {"compose.yml": "services:\n  db:\n    image: postgres:16\n    ports: ['5432:5432']\n"}
def pkg(n): return {f"{n}/pyproject.toml": f'[project]\nname = "{n}"\ndependencies = ["fastapi"]\n', f"{n}/config.py": 'U = "postgresql://a@localhost:5432/a"\n'}
MODELS = '''
    class User(Base):
        __tablename__ = "users"
    class Item(SQLModel, table=True):
        id: int
    class ItemPublic(SQLModel):
        id: int
'''

def tables(repo, files):
    repo.write({**PG, **files}).commit()
    return {t["name"]: t for t in build(repo.root)["tables"]}

def ops(t): return {(u["service"], u["op"], u["line"]) for u in t["usages"]}

def test_orm(repo):
    t = tables(repo, {**pkg("api"), "api/app/models.py": MODELS, "api/app/crud.py": '''
        from app.models import User, Item as I
        from app import models
        def a(session, user_in: User, ids):
            session.add(user_in)
            row = session.get(I, 1)
            session.delete(row)
            session.exec(select(func.count(User.id)).join(models.Item))
            session.query(User).filter(User.id == 1).delete()
            session.execute(update(User).where(User.id == 1))
            x = User.model_validate(user_in)
            db.session.merge(x)
            ids.add(user_in)
            other = thing()
            session.add(other)
            {}.get(User)
    '''})
    assert set(t) == {"users", "item"}
    assert ops(t["users"]) == {("api", "write", 4), ("api", "read", 7), ("api", "write", 8), ("api", "write", 9), ("api", "write", 11)}
    assert ops(t["item"]) == {("api", "read", 5), ("api", "write", 6), ("api", "read", 7)}
    assert t["users"]["store"] == "postgresql" and not t["users"]["shared"]
    assert t["users"]["models"][0]["line"] == 1

def test_same_class_name_elsewhere_is_not_the_model(repo):
    t = tables(repo, {**pkg("api"), **pkg("web"), "api/app/models.py": MODELS,
        "web/x.py": "from web.schemas import User\ndef f(session):\n    session.add(User())\n    select(User)\n"})
    assert t["users"]["usages"] == []

def test_shared(repo):
    t = tables(repo, {**pkg("api"), **pkg("jobs"), "api/app/models.py": MODELS,
        "api/a.py": "from app.models import User\nsession.add(User())\n",
        "jobs/j.py": 'cur.execute("update users set x = 1")\nq = "Select a file from the list"\nlog("Update users to set x")\n',
        "jobs/migrations/m.py": 'op.execute("DELETE FROM users")\n',
        "jobs/s.ts": "db.query(`SELECT * FROM audit a JOIN users u ON 1=1`); sql`insert into audit (x) values (1)`;\n"})
    assert t["users"]["shared"] and t["users"]["confidence"] == "high"
    assert ("jobs", "write", 1) in ops(t["users"])
    assert ops(t["audit"]) == {("jobs", "read", 1), ("jobs", "write", 1)}
    assert set(t) == {"users", "item", "audit"} and not t["audit"]["shared"]

def test_sql():
    f = lambda s, e=True: set(sql_tables(s, e))
    noisy = "SELECT EXTRACT(YEAR FROM ts), 'from x' FROM public.\"orders\" o -- from y\n JOIN s.lines l ON a IS DISTINCT FROM b"
    assert f(noisy) == {("orders", "read"), ("s.lines", "read")}
    assert f("WITH a AS (SELECT 1 FROM t1), b AS (SELECT 1 FROM a) SELECT * FROM b") == {("t1", "read")}
    assert f("INSERT INTO x(a) SELECT a FROM y ON CONFLICT (a) DO UPDATE SET a=1") == {("x", "write"), ("y", "read")}
    assert f("DELETE   FROM\n x WHERE 1") == {("x", "write")}
    assert f("UPDATE x AS u SET a=1 FROM y") == {("x", "write"), ("y", "read")}
    assert f("SELECT * FROM generate_series(1,2)") == f("SELECT * FROM {t}") == f("SELECT * FROM pre_{t}") == f("SELECT * FROM ${t}") == set()
    assert f("SELECT * FROM x.{t}") == set() == f("select a from b", False)
    assert f("SELECT a FROM x FOR UPDATE") == {("x", "read")}
