import json

from lens.cli import main
from lens.modules import build_card
from lens.modules.card import _glob_rx
from test_modules import PY, TS

CARD = {
    "backend/app/api/routes.py": '''
        import os
        import typing
        from fastapi import APIRouter
        from app.db.session import get_session
        from ..core import config

        router = APIRouter()
        TOKEN = os.environ.get("API_TOKEN")
        DEBUG = os.getenv('APP_DEBUG')

        @router.get("/users")
        def list_users():
            return get_session()

        def _private():
            return os.environ["SECRET_KEY"]
    ''',
    "backend/.env": "SECRET_KEY=hunter2-value\n",
    "backend/tests/test_routes.py": "from app.api.routes import list_users\n\ndef test_it():\n    assert list_users\n",
    "backend/tests/test_db.py": "from app.db.session import get_session\n",
    "e2e/test_flow.py": "from app.api.routes import list_users\n",
    ".github/CODEOWNERS": "# owners\n*.py @py-team\n/backend/ @backend-team @alice\n/frontend/ @web\n",
}


def test_card_api_imports_env_owners_tests_and_churn(repo):
    repo.write(PY | CARD).commit("one")
    repo.write({"backend/app/api/deps.py": "import app.db.models\nX = 1\n"}).commit("two")
    c = build_card(repo.root, "backend/app/api", d="backend")
    api = {a["name"]: a for a in c["api"]}
    assert api["GET /users"]["kind"] == "route" and api["GET /users"]["line"] == 11
    assert api["list_users"]["kind"] == "function" and "_private" not in api
    assert c["imports"]["internal"] == [{"module": "backend/app/db", "count": 2}, {"module": "backend/app/core", "count": 1}]
    assert c["imports"]["packages"] == [{"name": "fastapi", "count": 1}]  # os and typing are the standard library
    assert {e["name"] for e in c["env"]} == {"API_TOKEN", "APP_DEBUG", "SECRET_KEY"}
    assert [o["pattern"] for o in c["owners"]] == ["*.py", "/backend/"] and c["owners"][-1]["owners"] == ["@backend-team", "@alice"]
    assert c["owners"][-1]["line"] == 3
    # test_db imports another module; e2e/ is outside the service and still counts.
    assert c["tests"] == [{"file": "backend/tests/test_routes.py"}, {"file": "e2e/test_flow.py"}]
    assert c["churn"]["commits"] == 2 and c["churn"]["authors"] == [{"name": "t", "commits": 2}] and c["churn"]["add"] > 10
    assert "hunter2" not in json.dumps(c)  # .env values are never read


def test_card_fast_skips_churn_and_ts_aliases_are_not_packages(repo):
    repo.write(TS).commit()
    c = build_card(repo.root, "frontend/src/pages", d="frontend", fast=True)
    assert c["churn"] is None and c["fast"]
    assert c["imports"]["packages"] == [{"name": "react", "count": 1}]  # '@/missing' is an alias, not a package
    assert {"module": "frontend/src/lib", "count": 1} in c["imports"]["internal"]
    assert {a["name"] for a in c["api"]} == {"Home", "About"}
    assert c["owners"] == [] and c["env"] == []


def test_ts_routes_and_env(repo):
    repo.write({
        "svc/src/api/users.ts": """
            const router = express.Router();
            router.get('/users/:id', (req, res) => res.json(process.env.DB_URL));
            // router.post('/old', handler) is commented out
            const key = import.meta.env.VITE_KEY;
        """,
        "svc/src/api/users.controller.ts": "@Controller('users')\nexport class Users {\n  @Post('login')\n  login() { return 1; }\n}\n",
        "svc/src/api/x.ts": "export const x = 1;\n",
    }).commit()
    c = build_card(repo.root, "svc/src/api", d="svc", fast=True)
    routes = {a["name"] for a in c["api"] if a["kind"] == "route"}
    assert routes == {"GET /users/:id", "POST login"}
    assert {e["name"] for e in c["env"]} == {"DB_URL", "VITE_KEY"}


def test_codeowners_patterns():
    assert _glob_rx("/backend/").match("backend/app/x.py")
    assert not _glob_rx("/backend/").match("other/backend/x.py")
    assert _glob_rx("docs/").match("a/docs/x.md")
    assert _glob_rx("*.py").match("a/b/c.py") and not _glob_rx("*.py").match("a/b/c.ts")
    assert _glob_rx("/src/**/api").match("src/a/b/api/x.ts") and _glob_rx("/src/**/api").match("src/api")


def test_cli_card_writes_file(repo):
    repo.write(PY).commit()
    main(["card", "--repo", str(repo.root), "--path", "backend/app/db", "--dir", "backend", "--fast"])
    c = json.loads((repo.root / ".git" / "lens" / "modules" / "backend--app--db.card.json").read_text())
    assert c["path"] == "backend/app/db" and c["churn"] is None


def test_codeowners_dir_star_and_unowning_rules(repo):
    repo.write({
        ".github/CODEOWNERS": "/docs/* @writers\n/backend/ @team\n/backend/generated/\n",
        "backend/generated/a.py": "x = 1\n", "backend/generated/b.py": "y = 1\n", "backend/generated/c.py": "z = 1\n",
    }).commit()
    assert not _glob_rx("/docs/*").match("docs/a/b.md") and _glob_rx("/docs/*").match("docs/a.md")
    c = build_card(repo.root, "backend/generated", d="backend", fast=True)
    assert [(o["pattern"], o["owners"]) for o in c["owners"]] == [("/backend/", ["@team"]), ("/backend/generated/", [])]


def test_env_from_the_syntax_tree_not_comments(repo):
    repo.write({
        "svc/m/a.py": '''
            import os
            from os import environ
            # TOKEN = os.getenv("OLD_KEY")
            DOC = "os.environ['IN_A_STRING']"
            A = environ["FROM_IMPORT"]
            B = os.environ.setdefault("WITH_DEFAULT", "x")
        ''',
        "svc/m/b.ts": "// process.env.COMMENTED\nconst { DB_HOST, DB_PORT: port } = process.env;\nexport const b = 1;\n",
        "svc/m/c.ts": "export const c = 1;\n",
    }).commit()
    c = build_card(repo.root, "svc/m", d="svc", fast=True)
    assert {e["name"] for e in c["env"]} == {"FROM_IMPORT", "WITH_DEFAULT", "DB_HOST", "DB_PORT"}


def test_flask_methods_and_multiline_route_decorators(repo):
    repo.write({
        "svc/m/a.py": '''
            @app.route("/login", methods=["GET", "POST"])
            def login():
                return 1

            @bp.route("/any")
            def anything():
                return 1

            @router.get(
                "/split",
            )
            def split():
                return 1
        ''',
        "svc/m/b.py": "x = 1\n", "svc/m/c.py": "y = 1\n",
    }).commit()
    c = build_card(repo.root, "svc/m", d="svc", fast=True)
    routes = {a["name"]: a["line"] for a in c["api"] if a["kind"] == "route"}
    assert routes == {"GET|POST /login": 1, "ANY /any": 5, "GET /split": 9}
    assert c["tests"] is None  # --fast leaves tests to the full card
