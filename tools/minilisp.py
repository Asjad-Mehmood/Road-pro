"""A small AutoLISP interpreter for testing RoadPro's pure functions outside AutoCAD.

It reads every (defun ...) in RoadPro.lsp (other top-level forms are skipped), and runs them
with the common AutoLISP built-ins. AutoCAD-only functions (the registry, getvar, ssget,
ActiveX) are supplied by the test as Python callables in `Lisp.env`.
"""
import math
import re


class Sym(str):
    pass


class LispError(Exception):
    pass


class CatchAllError:
    def __init__(self, msg):
        self.msg = msg


NIL = None
T = Sym("t")
QUOTE = Sym("quote")


def tokenize(src):
    toks, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in " \t\r\n":
            i += 1
        elif c == ";":
            if src.startswith(";|", i):
                j = src.find("|;", i + 2)
                i = n if j < 0 else j + 2
            else:
                j = src.find("\n", i)
                i = n if j < 0 else j
        elif c in "()'":
            toks.append(c)
            i += 1
        elif c == '"':
            j, s = i + 1, []
            while src[j] != '"':
                if src[j] == "\\":
                    e = src[j + 1]
                    s.append({"n": "\n", "t": "\t", "r": "\r", "e": "\x1b"}.get(e, e))
                    j += 2
                else:
                    s.append(src[j])
                    j += 1
            toks.append(("str", "".join(s)))
            i = j + 1
        else:
            j = i
            while j < n and src[j] not in " \t\r\n()';\"":
                j += 1
            toks.append(("atom", src[i:j]))
            i = j
    return toks


def atom(t):
    if re.fullmatch(r"[+-]?\d+", t):
        return int(t)
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?", t):
        return float(t)
    u = t.upper()
    if u == "NIL":
        return NIL
    return Sym(t.lower())


def parse(toks):
    out, stack = [], []
    cur = out
    quote_marks = []  # per nesting level: count of pending quotes
    pend = [0]

    def push(x):
        nonlocal cur
        while pend[-1]:
            pend[-1] -= 1
            x = [QUOTE, x]
        cur.append(x)

    for t in toks:
        if t == "(":
            stack.append(cur)
            cur = []
            pend.append(0)
        elif t == ")":
            done = cur
            pend.pop()
            cur = stack.pop()
            # dotted pair: (a . b)
            if len(done) == 3 and done[1] == Sym("."):
                done = DottedPair(done[0], done[2])
            push(done)
        elif t == "'":
            pend[-1] += 1
        elif t[0] == "str":
            push(t[1])
        else:
            push(atom(t[1]))
    return out


class DottedPair:
    def __init__(self, a, b):
        self.a, self.b = a, b

    def __eq__(self, o):
        return isinstance(o, DottedPair) and self.a == o.a and self.b == o.b

    def __repr__(self):
        return f"({self.a!r} . {self.b!r})"


def to_list(x):
    if x is None:
        return []
    return x


def truthy(x):
    return not (x is None or x == [])


def lbool(b):
    return T if b else NIL


def num_eq(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return a == b


def wcmatch(s, pat):
    for p in split_wc(pat):
        neg = p.startswith("~")
        if neg:
            p = p[1:]
        rx = wc_to_re(p)
        m = re.fullmatch(rx, s, re.S) is not None
        if m != neg:
            return True
    return False


def split_wc(pat):
    parts, cur, i = [], "", 0
    while i < len(pat):
        c = pat[i]
        if c == "`" and i + 1 < len(pat):
            cur += pat[i:i + 2]
            i += 2
            continue
        if c == ",":
            parts.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    parts.append(cur)
    return parts


def wc_to_re(p):
    rx, i = "", 0
    while i < len(p):
        c = p[i]
        if c == "`":
            rx += re.escape(p[i + 1])
            i += 2
            continue
        rx += {"*": ".*", "?": ".", "#": "[0-9]", "@": "[A-Za-z]", ".": "[^A-Za-z0-9]"}.get(c, re.escape(c))
        if c == "[":
            j = p.index("]", i)
            body = p[i + 1:j]
            rx = rx[:-2] + ("[^" + body[1:] + "]" if body.startswith("~") else "[" + body + "]")
            i = j
        i += 1
    return rx


class Lambda:
    def __init__(self, name, params, locs, body, lisp):
        self.name, self.params, self.locs, self.body, self.lisp = name, params, locs, body, lisp

    def __call__(self, *args):
        L = self.lisp
        if len(args) != len(self.params):
            raise LispError(f"too few/many arguments: {self.name} wants {len(self.params)}, got {len(args)}")
        names = self.params + self.locs
        saved = {k: L.vars.get(k, _UNSET) for k in names}
        try:
            for k, v in zip(self.params, args):
                L.vars[k] = v
            for k in self.locs:
                L.vars[k] = NIL
            r = NIL
            for f in self.body:
                r = L.eval(f)
            return r
        finally:
            for k, v in saved.items():
                if v is _UNSET:
                    L.vars.pop(k, None)
                else:
                    L.vars[k] = v


_UNSET = object()


class Lisp:
    def __init__(self):
        self.vars = {}
        self.funcs = {}
        self.out = []
        self.env = {}  # python callables by lisp name (AutoCAD mocks)
        self.calls = []
        self._builtins()

    # ---------- loading
    def load_defuns(self, path, only_defuns=True):
        src = open(path, encoding="utf-8", errors="replace").read()
        forms = parse(tokenize(src))
        n = 0
        for f in forms:
            if isinstance(f, list) and f and f[0] == Sym("defun"):
                self.eval(f)
                n += 1
        self.forms = forms
        return n

    def run_toplevel_setqs(self, names):
        """Evaluate top-level (setq NAME ...) forms for the given variable names."""
        for f in self.forms:
            if isinstance(f, list) and len(f) >= 3 and f[0] == Sym("setq") and f[1] in names:
                self.eval(f)

    # ---------- evaluation
    def fn(self, name):
        name = Sym(name.lower()) if isinstance(name, str) else name
        if name in self.env:
            return self.env[name]
        if name in self.funcs:
            return self.funcs[name]
        if name in self.builtins:
            return self.builtins[name]
        raise LispError(f"no function definition: {name.upper()}")

    def call(self, name, *args):
        return self.fn(name)(*args)

    def eval(self, x):
        if isinstance(x, Sym):
            if x == T:
                return T
            return self.vars.get(x, NIL)
        if not isinstance(x, list):
            return x
        if not x:
            return NIL
        h = x[0]
        if isinstance(h, Sym) and h in self.special:
            return self.special[h](x[1:])
        if isinstance(h, list):
            f = self.eval(h)
        else:
            f = self.fn(h)
        args = [self.eval(a) for a in x[1:]]
        return f(*args)

    # ---------- special forms
    def _builtins(self):
        S = self.special = {}

        def setq(a):
            r = NIL
            for i in range(0, len(a), 2):
                r = self.eval(a[i + 1])
                self.vars[a[i]] = r
            return r

        def defun(a):
            name, plist, body = a[0], a[1] or [], a[2:]
            if "/" in plist:
                k = plist.index("/")
                params, locs = plist[:k], plist[k + 1:]
            else:
                params, locs = plist, []
            self.funcs[name] = Lambda(name, list(params), list(locs), body, self)
            return name

        def if_(a):
            if truthy(self.eval(a[0])):
                return self.eval(a[1])
            return self.eval(a[2]) if len(a) > 2 else NIL

        def cond(a):
            for cl in a:
                v = self.eval(cl[0])
                if truthy(v):
                    for f in cl[1:]:
                        v = self.eval(f)
                    return v
            return NIL

        def progn(a):
            r = NIL
            for f in a:
                r = self.eval(f)
            return r

        def while_(a):
            r = NIL
            while truthy(self.eval(a[0])):
                for f in a[1:]:
                    r = self.eval(f)
            return r

        def repeat(a):
            r = NIL
            for _ in range(int(self.eval(a[0]))):
                for f in a[1:]:
                    r = self.eval(f)
            return r

        def foreach(a):
            var, lst = a[0], to_list(self.eval(a[1]))
            saved = self.vars.get(var, _UNSET)
            r = NIL
            try:
                for v in lst:
                    self.vars[var] = v
                    for f in a[2:]:
                        r = self.eval(f)
            finally:
                if saved is _UNSET:
                    self.vars.pop(var, None)
                else:
                    self.vars[var] = saved
            return r

        def and_(a):
            for f in a:
                if not truthy(self.eval(f)):
                    return NIL
            return T

        def or_(a):
            for f in a:
                if truthy(self.eval(f)):
                    return T
            return NIL

        def quote(a):
            return a[0]

        def lam(a):
            plist = a[0] or []
            if "/" in plist:
                k = plist.index("/")
                p, l = plist[:k], plist[k + 1:]
            else:
                p, l = plist, []
            return Lambda("lambda", list(p), list(l), a[1:], self)

        def function(a):
            f = a[0]
            return self.eval(f) if isinstance(f, list) else self.fn(f)

        S.update({Sym("setq"): setq, Sym("defun"): defun, Sym("if"): if_, Sym("cond"): cond,
                  Sym("progn"): progn, Sym("while"): while_, Sym("repeat"): repeat,
                  Sym("foreach"): foreach, Sym("and"): and_, Sym("or"): or_, QUOTE: quote,
                  Sym("lambda"): lam, Sym("function"): function})

        def as_fn(f):
            if callable(f):
                return f
            if isinstance(f, list):  # '(lambda ...)
                return self.eval(f)
            return self.fn(f)

        def arith(op, ints):
            def f(*a):
                if not a:
                    return 0
                r = a[0]
                if op == "-" and len(a) == 1:
                    return -r
                if op == "/" and len(a) == 1:
                    return r
                for b in a[1:]:
                    if op == "+":
                        r = r + b
                    elif op == "-":
                        r = r - b
                    elif op == "*":
                        r = r * b
                    else:
                        if b == 0:
                            raise LispError("divide by zero")
                        r = int(r / b) if isinstance(r, int) and isinstance(b, int) else r / b
                return r
            return f

        def cmp(op):
            def f(*a):
                return lbool(all(op(a[i], a[i + 1]) for i in range(len(a) - 1)))
            return f

        def car(x):
            if isinstance(x, DottedPair):
                return x.a
            return x[0] if x else NIL

        def cdr(x):
            if isinstance(x, DottedPair):
                return x.b
            return x[1:] or NIL if x else NIL

        def cons(a, b):
            if b is None:
                return [a]
            if isinstance(b, list):
                return [a] + b
            return DottedPair(a, b)

        def member(x, l):
            l = to_list(l)
            for i, v in enumerate(l):
                if v == x:
                    return l[i:]
            return NIL

        def nth(i, l):
            l = to_list(l)
            return l[i] if 0 <= i < len(l) else NIL

        def append(*ls):
            r = []
            for l in ls:
                r += to_list(l)
            return r or NIL

        def mapcar(f, *ls):
            f = as_fn(f)
            ls = [to_list(l) for l in ls]
            return [f(*z) for z in zip(*ls)] or NIL

        def catch_all(f, args):
            try:
                return as_fn(f)(*to_list(args))
            except LispError as e:
                return CatchAllError(str(e))

        def dist(a, b):
            if len(a) > 2 and len(b) > 2:
                return math.dist(a[:3], b[:3])
            return math.dist(a[:2], b[:2])

        def princ(x=NIL, *_):
            self.out.append(x if isinstance(x, str) else repr(x))
            return x

        def strcase(s, lower=NIL):
            return s.lower() if truthy(lower) else s.upper()

        def substr(s, start, n=None):
            s0 = start - 1
            return s[s0:] if n is None else s[s0:s0 + n]

        def vl_string_search(pat, s, start=0):
            r = s.find(pat, start)
            return NIL if r < 0 else r

        def rem(a, *b):
            r = a
            for x in b:
                r = math.fmod(r, x) if isinstance(r, float) or isinstance(x, float) else int(math.fmod(r, x))
            return r

        def eq_(a, b):
            return lbool(a == b)

        def equal(a, b, fuzz=0.0):
            def eqf(x, y):
                if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                    return abs(x - y) <= fuzz
                if isinstance(x, list) and isinstance(y, list):
                    return len(x) == len(y) and all(eqf(p, q) for p, q in zip(x, y))
                return x == y
            return lbool(eqf(a, b))

        def last(l):
            l = to_list(l)
            return l[-1] if l else NIL

        def angle(a, b):
            return math.atan2(b[1] - a[1], b[0] - a[0]) % (2 * math.pi)

        def polar(p, a, d):
            return [p[0] + d * math.cos(a), p[1] + d * math.sin(a)] + list(p[2:3])

        B = self.builtins = {}
        B.update({
            "+": arith("+", True), "-": arith("-", True), "*": arith("*", True), "/": arith("/", True),
            "<": cmp(lambda a, b: a < b), ">": cmp(lambda a, b: a > b),
            "<=": cmp(lambda a, b: a <= b), ">=": cmp(lambda a, b: a >= b),
            "=": cmp(num_eq), "/=": lambda a, b: lbool(not num_eq(a, b)),
            "1+": lambda a: a + 1, "1-": lambda a: a - 1, "abs": abs,
            "min": lambda *a: min(a), "max": lambda *a: max(a), "sqrt": lambda a: math.sqrt(a),
            "sin": math.sin, "cos": math.cos, "atan": lambda a, b=None: math.atan(a) if b is None else math.atan2(a, b),
            "fix": lambda a: int(a), "float": float, "rem": rem, "expt": lambda a, b: a ** b,
            "minusp": lambda a: lbool(a < 0), "zerop": lambda a: lbool(a == 0),
            "numberp": lambda a: lbool(isinstance(a, (int, float))),
            "not": lambda a: lbool(not truthy(a)), "null": lambda a: lbool(not truthy(a)),
            "eq": eq_, "equal": equal,
            "list": lambda *a: list(a) or NIL, "cons": cons, "car": car, "cdr": cdr,
            "cadr": lambda x: car(cdr(x)), "caddr": lambda x: car(cdr(cdr(x))),
            "cddr": lambda x: cdr(cdr(x)), "caar": lambda x: car(car(x)), "cdar": lambda x: cdr(car(x)),
            "nth": nth, "length": lambda l: len(to_list(l)), "append": append, "reverse": lambda l: list(reversed(to_list(l))) or NIL,
            "member": member, "last": last, "mapcar": mapcar, "apply": lambda f, a: as_fn(f)(*to_list(a)),
            "assoc": lambda k, l: next((p for p in to_list(l) if car(p) == k), NIL),
            "vl-remove-if-not": lambda f, l: [v for v in to_list(l) if truthy(as_fn(f)(v))] or NIL,
            "vl-remove-if": lambda f, l: [v for v in to_list(l) if not truthy(as_fn(f)(v))] or NIL,
            "vl-remove": lambda x, l: [v for v in to_list(l) if v != x] or NIL,
            "vl-sort": lambda l, f: sorted_lisp(to_list(l), as_fn(f)),
            "vl-catch-all-apply": catch_all,
            "vl-catch-all-error-p": lambda x: lbool(isinstance(x, CatchAllError)),
            "vl-catch-all-error-message": lambda x: x.msg,
            "strcat": lambda *a: "".join(a), "itoa": lambda i: str(int(i)),
            "atoi": lambda s: int(m.group()) if (m := re.match(r"\s*[+-]?\d+", s)) else 0,
            "atof": lambda s: float(m.group()) if (m := re.match(r"\s*[+-]?(\d+\.?\d*|\.\d+)", s)) else 0.0,
            "rtos": lambda x, *a: f"{x:.{a[1] if len(a) > 1 else 4}f}",
            "strcase": strcase, "strlen": lambda *a: sum(len(s) for s in a), "substr": substr,
            "wcmatch": lambda s, p: lbool(wcmatch(s, p)), "vl-string-search": vl_string_search,
            "distance": dist, "angle": angle, "polar": polar, "princ": princ, "prin1": princ, "print": princ,
            "terpri": lambda: NIL, "vl-load-com": lambda: NIL,
            "open": lisp_open, "read-line": lisp_read_line,
            "close": lambda f: f.close(),
        })
        self.builtins = {Sym(k): v for k, v in B.items()}


def lisp_open(fn, mode):
    try:
        return open(fn, {"r": "r", "w": "w", "a": "a"}[mode.lower()], encoding="utf-8", errors="replace")
    except OSError:
        return NIL


def lisp_read_line(f):
    l = f.readline()
    return l.rstrip("\r\n") if l else NIL  # "" for an empty line, nil at the end


def sorted_lisp(l, f):
    import functools
    return sorted(l, key=functools.cmp_to_key(lambda a, b: -1 if truthy(f(a, b)) else (1 if truthy(f(b, a)) else 0))) or NIL
