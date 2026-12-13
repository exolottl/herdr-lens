from lens.diff.hunks import changed_lines, code_for, hunks

DIFF = """\
diff --git a/x.py b/x.py
--- a/x.py
+++ b/x.py
@@ -1,4 +1,5 @@
 def a():
-    return 1
+    return 2
+
 def b():
     pass
@@ -10 +11,2 @@ def c():
-x = 1
+x = 2
+y = 3
"""


def test_hunks_parse_starts_and_counts():
    hs = hunks(DIFF)
    assert [(h["old"], h["new"]) for h in hs] == [((1, 4), (1, 5)), ((10, 1), (11, 2))]


def test_changed_lines_tracks_both_sides():
    new, old = changed_lines(hunks(DIFF))
    assert new == {2, 3, 11, 12}
    assert old == {2, 10}


def test_code_for_returns_overlapping_hunks_only():
    hs = hunks(DIFF)
    assert code_for(hs, (11, 12), "new")[0].startswith("@@ -10")
    assert code_for(hs, (6, 8), "new") == []
