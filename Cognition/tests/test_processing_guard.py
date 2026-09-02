import ast


def test_think_and_reply_sets_processing_true_and_resets_in_finally():
    src = open("Alpha.py", encoding="utf-8").read()
    tree = ast.parse(src)
    func = next(
        (n for n in ast.walk(tree)
         if isinstance(n, ast.FunctionDef) and n.name == "think_and_reply"),
        None,
    )
    assert func is not None, "think_and_reply not found"

    def _sets_processing(nodes, value):
        for n in ast.walk(ast.Module(body=list(nodes), type_ignores=[])):
            if isinstance(n, ast.Assign):
                for tgt in n.targets:
                    if (isinstance(tgt, ast.Attribute) and tgt.attr == "processing"
                            and isinstance(n.value, ast.Constant) and n.value.value is value):
                        return True
        return False

    # processing set True somewhere in the body before the work
    assert _sets_processing(func.body, True), "think_and_reply must set self.processing = True"
    # reset to False inside a finally block
    finallies = [n for n in ast.walk(func) if isinstance(n, ast.Try) and n.finalbody]
    assert any(_sets_processing(t.finalbody, False) for t in finallies), \
        "think_and_reply must reset self.processing = False in a finally block"


def test_alpha_and_test_py_are_byte_identical():
    a = open("Alpha.py", "rb").read()
    b = open("test.py", "rb").read()
    assert a == b, "Alpha.py and test.py must be byte-identical"
