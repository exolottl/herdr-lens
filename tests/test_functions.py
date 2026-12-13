from lens.parse.functions import functions

TS = b"""
export function top(a) { return helper(a); }
const arrow = async (x) => { other.call(x); };
const wrapped = asyncHandler(async (req, res) => { res.json(load()); });
class Svc {
  method() { this.repo.find(); }
  field = () => compute();
}
"""

PY = b"""
def top():
    return helper()

class Svc:
    @property
    def name(self):
        return self.repo.load()

    def run(self):
        top()
"""


def by_qual(fns):
    return {f["qual"]: f for f in fns}


def test_typescript_functions_and_calls():
    f = by_qual(functions(TS, "ts"))
    assert set(f) == {"top", "arrow", "wrapped", "Svc.method", "Svc.field"}
    assert f["top"]["calls"] == {"helper"}
    assert f["arrow"]["calls"] == {"call"}
    assert {"json", "load"} <= f["wrapped"]["calls"]
    assert f["Svc.method"]["calls"] == {"find"}
    assert f["top"]["start"] == 2 and f["top"]["end"] == 2


def test_python_functions_methods_and_decorators():
    f = by_qual(functions(PY, "py"))
    assert set(f) == {"top", "Svc.name", "Svc.run"}
    assert f["Svc.name"]["calls"] == {"load"}
    assert f["Svc.run"]["calls"] == {"top"}


def test_unparseable_input_returns_empty_or_partial_without_raising():
    assert isinstance(functions(b"def (:", "py"), list)
