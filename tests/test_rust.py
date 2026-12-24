from lens.arch import build
from lens.diff import build_diff
from lens.parse.functions import functions

RUST = b'''use x::y;
#[get("/")]
pub async fn top() { helper(); a::b::load(); self.repo.find()?.go(); parse_as::<u8>(x); println!("{}", inner(1)); Svc::new() }
impl<T> Svc<T> { pub fn run(&self) { let c = || deep(); } }
impl From<io::Error> for Error { fn from(e: io::Error) -> Self { wrap(e) } }
impl From<fmt::Error> for Error { fn from(e: fmt::Error) -> Self { other(e) } }
trait Store { fn required(&self); fn provided(&self) { z1() } }
mod m { fn nested() {} }
#[test]
fn checks() {}
#[cfg(test)]
mod tests { fn t() {} }
'''


def test_functions():
    f = {x["qual"]: x for x in functions(RUST, "rust")}
    assert set(f) == {"top", "Svc.run", "Error.From<io::Error>.from", "Error.From<fmt::Error>.from", "Store.provided", "m.nested"}
    assert f["top"]["calls"] == {"helper", "load", "find", "go", "parse_as", "inner"}
    assert f["Svc.run"]["calls"] == {"deep"}
    assert (f["top"]["start"], f["top"]["end"]) == (2, 3)


def test_diff(repo):
    repo.write({"src/a.rs": "pub fn price() -> i32 { 1 }\n", "src/b.rs": 'fn total() { println!("{}", price()); }\n',
                "src/tests.rs": "fn check() { price(); }\n"}).commit()
    repo.git("switch", "-qc", "f")
    repo.write({"src/a.rs": "pub fn price() -> i32 { 2 }\n"}).commit()
    d = build_diff(repo.root, "main")
    assert {(n["qual"], n["role"]) for n in d["nodes"]} == {("price", "changed"), ("total", "caller")}


def test_crates(repo):
    repo.write({
        "Cargo.toml": '[workspace]\nmembers = ["rs/apps/*", "core"]\n[workspace.dependencies]\nshop-core = { path = "core" }\n',
        "rs/apps/api/Cargo.toml": '[package]\nname = "api"\n[features]\nshop-core = []\n[dependencies]\naxum = "0.8"\nshop-core.workspace = true\n',
        "rs/apps/api/src/main.rs": 'use aws_sdk_s3::Client;\nfn main() {\n  let l = TcpListener::bind("0.0.0.0:3000");\n  axum::serve(l, app);\n}\n',
        "rs/apps/grpc/Cargo.toml": '[package]\nname = "grpc"\n[dependencies]\ntonic = "1"\n[dev-dependencies]\nshop-core = { path = "../../../core" }\n',
        "rs/apps/grpc/src/main.rs": 'fn main() {\n  let addr = "[::1]:50051".parse();\n  Server::builder().serve(addr);\n}\n',
        "core/Cargo.toml": '[package]\nname = "shop-core"\n[dependencies]\naxum = "0.8"\n',
        "core/src/lib.rs": '/// axum::serve(l, app)\nfn t() { TcpListener::bind("127.0.0.1:4000"); }\n',
        "core/examples/demo/Cargo.toml": '[package]\nname = "demo"\n',
        "web/package.json": '{"name": "web", "dependencies": {"vite": "5"}, "scripts": {"dev": "vite --port 5173"}}',
        "package.json": '{"workspaces": ["web"]}',
        "web/a.ts": 'fetch("http://localhost:3000/api")\n',
    }).commit()
    a = build(repo.root)
    assert {n["dir"]: (n["kind"], n["sub"]) for n in a["nodes"] if "dir" in n} == {
        "rs/apps/api": ("app", "Axum :3000"), "rs/apps/grpc": ("app", "gRPC :50051"), "core": ("lib", "library"), "web": ("app", "Vite :5173")}
    e = {(x["from"], x["to"], x["kind"]): x["evidence"][0] for x in a["edges"]}
    assert set(e) == {("api", "core", "import"), ("api", "aws-s3", "external"), ("web", "api", "http")}
    assert e[("api", "core", "import")]["line"] == 7


def test_port_from_socket_address(repo):
    repo.write({"Cargo.toml": '[package]\nname = "one"\n[dependencies]\nwarp = "0.3"\n',
                "src/main.rs": "fn main() { warp::serve(r).run(([127, 0, 0, 1], 3030)); }\n"}).commit()
    assert build(repo.root)["nodes"][0]["sub"] == "Warp :3030"
