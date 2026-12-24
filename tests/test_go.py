from lens.arch import build
from lens.diff import build_diff
from lens.parse.functions import functions

GO = b'''package a
type S[T any] struct{}
func top() int { return helper() }
func (s *S[T]) Run(x int) { s.repo.Load(); Map[int](x); pkg.Do[int](x); a := []byte("x"); go bg() }
func (Plain) Close() {}
var h, K = 1, 2
var Handler = func() { inner() }
var (
  Two = func() {}
  n = 3
)
'''

def test_functions():
    f = {x["qual"]: x for x in functions(GO, "go")}
    assert set(f) == {"top", "S.Run", "Plain.Close", "Handler", "Two"}
    assert f["top"]["calls"] == {"helper"} and f["Handler"]["calls"] == {"inner"}
    assert f["S.Run"]["calls"] == {"Load", "Map", "Do", "bg"}
    assert (f["Two"]["start"], f["Two"]["end"]) == (9, 9)

def test_diff(repo):
    repo.write({"a/x.go": "package a\nfunc Price() int { return 1 }\n", "b/y.go": "package b\nfunc Total() int { return a.Price() }\n",
        "b/y_test.go": "package b\nfunc TestTotal() { a.Price() }\n"}).commit()
    repo.git("switch", "-qc", "f")
    repo.write({"a/x.go": "package a\nfunc Price() int { return 2 }\n"}).commit()
    d = build_diff(repo.root, "main")
    assert {(n["qual"], n["role"]) for n in d["nodes"]} == {("Price", "changed"), ("Total", "caller")}

def test_modules(repo):
    repo.write({
        "go.mod": 'module example.com/shop/v2\n\ngo 1.22\n\nrequire example.com/shop/lib v0.0.0\n',
        "main.go": 'package main\nimport (\n  "github.com/gin-gonic/gin"\n  "github.com/aws/aws-sdk-go-v2/service/s3"\n)\nfunc main() { r.Run(":8080") }\n',
        "lib/go.mod": 'module example.com/shop/lib\nrequire (\n  github.com/labstack/echo/v4 v4.1.0 // indirect\n)\n',
        "lib/l.go": 'package lib\nimport "cloud.google.com/go/storage"\n// see ListenAndServe docs\n',
        "web/package.json": '{"name": "web", "dependencies": {"vite": "5"}, "scripts": {"dev": "vite --port 5173"}}',
        "package.json": '{"workspaces": ["web"]}',
        "web/a.ts": 'fetch("http://localhost:8080/api")\n',
        "vendor/x/go.mod": "module x\n",
    }).commit()
    a = build(repo.root)
    n = {x["dir"]: x for x in a["nodes"] if "dir" in x}
    assert set(n) == {".", "lib", "web"}
    root = n["."]["id"]
    assert n["."]["sub"] == "Gin :8080" and n["."]["kind"] == "app"
    assert n["lib"]["kind"] == "lib" and n["lib"]["sub"] == "library"
    e = {(x["from"], x["to"], x["kind"]): x["evidence"][0] for x in a["edges"]}
    assert set(e) == {(root, "lib", "import"), (root, "aws-s3", "external"), ("lib", "gcs", "external"), ("web", root, "http")}
    assert e[(root, "lib", "import")]["line"] == 5
