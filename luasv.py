"""luasv.py -- мінімальний читач WoW SavedVariables (Lua-таблиці).

Розуміє рядки, числа, true/false/nil, ключі [x] = і name =, а також
імпліцитні елементи масиву (Lua пише перший елемент без [1]=).
"""
import re

TOK = re.compile(
    r'\s*(?:--[^\n]*\n\s*)*'
    r'(?:(?P<p>[{}=,;\[\]])'
    r'|"(?P<s>(?:[^"\\]|\\.)*)"'
    r'|(?P<n>-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)'
    r'|(?P<id>[A-Za-z_][A-Za-z0-9_]*))', re.S)
KW = {"true": True, "false": False, "nil": None}


def _unesc(x):
    if "\\" not in x:
        return x
    return re.sub(r'\\(.)', lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), x)


def loads(s: str) -> dict:
    t = []
    pos = 0
    while True:
        m = TOK.match(s, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        if m.group("p"):
            t.append((m.group("p").replace(";", ","), None))
        elif m.group("s") is not None:
            t.append(("v", _unesc(m.group("s"))))
        elif m.group("n"):
            x = m.group("n")
            t.append(("v", float(x) if any(c in x for c in ".eE") else int(x)))
        else:
            w = m.group("id")
            t.append(("v", KW[w]) if w in KW else ("id", w))
    i = 0

    def val():
        nonlocal i
        if t[i][0] == "{":
            i += 1
            d = {}
            n = 1
            while t[i][0] != "}":
                if t[i][0] == "[":
                    i += 1
                    k = val()
                    i += 2
                    d[k] = val()
                elif t[i][0] == "id" and t[i + 1][0] == "=":
                    k = t[i][1]
                    i += 2
                    d[k] = val()
                else:
                    d[n] = val()
                    n += 1
                if t[i][0] == ",":
                    i += 1
            i += 1
            return d
        v = t[i][1]
        i += 1
        return v

    res = {}
    while i < len(t):
        name = t[i][1]
        i += 2
        res[name] = val()
    return res


def load(path: str) -> dict:
    with open(path, encoding="utf-8", errors="replace") as f:
        return loads(f.read())
