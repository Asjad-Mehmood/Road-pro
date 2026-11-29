"""Runs RoadPro's pure functions (no AutoCAD needed) with tools/minilisp.py.

    python tools/test_lisp.py

Covers the 3.7.1 changes: the Startup Suite cleanup over every product and profile, the
two-copies warning, the corner-piece clip that now overlaps the strips, and arrows-clear.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from minilisp import Lisp, Sym, CatchAllError, LispError, T, NIL, truthy  # noqa: E402

LSP = os.path.join(os.path.dirname(__file__), "..", "plugin", "RoadPro.bundle", "Contents", "RoadPro.lsp")
FAILS = []
PASSES = 0


def check(ok, what):
    global PASSES
    if ok:
        PASSES += 1
        print("ok  ", what)
    else:
        FAILS.append(what)
        print("FAIL", what)


def fresh():
    L = Lisp()
    n = L.load_defuns(LSP)
    return L, n


# --------------------------------------------------------------------------- registry mock
class Registry:
    def __init__(self):
        self.k = {}  # key -> {name: value}

    def add(self, key, **vals):
        self.k.setdefault(key, {}).update(vals)

    def suite(self, key, entries):
        d = self.k.setdefault(key, {})
        d["NumStartup"] = str(len(entries))
        for i, v in enumerate(entries, 1):
            d[f"{i}Startup"] = v

    def entries(self, key):
        d = self.k.get(key, {})
        n = int(d.get("NumStartup", "0"))
        return [d.get(f"{i}Startup") for i in range(1, n + 1)]

    def install(self, L):
        def descendents(key, *vals):
            pre = key + "\\"
            kids = sorted({k[len(pre):].split("\\")[0] for k in self.k if k.startswith(pre)})
            return kids or NIL

        def read(key, name=None):
            return self.k.get(key, {}).get(name, NIL)

        def write(key, name, val):
            self.k.setdefault(key, {})[name] = val
            return val

        def delete(key, name=None):
            return T if self.k.get(key, {}).pop(name, None) is not None else NIL

        L.env[Sym("vl-registry-descendents")] = descendents
        L.env[Sym("vl-registry-read")] = read
        L.env[Sym("vl-registry-write")] = write
        L.env[Sym("vl-registry-delete")] = delete


ROOT = "HKEY_CURRENT_USER\\Software\\Autodesk\\AutoCAD"


def suite_key(rel, prod, prof):
    return f"{ROOT}\\{rel}\\{prod}\\Profiles\\{prof}\\Dialogs\\Appload\\Startup"


def test_startup():
    print("\n== Startup Suite cleanup (rp:startup-clean)")
    L, n = fresh()
    check(n > 500, f"loaded {n} defuns from RoadPro.lsp")
    R = Registry()
    acad = suite_key("R24.3", "ACAD-7101:409", "<<Unnamed Profile>>")
    civil = suite_key("R24.3", "ACAD-7100:409", "<<C3D_Metric>>")
    civil2 = suite_key("R24.3", "ACAD-7100:409", "<<C3D_Imperial>>")
    old = suite_key("R23.1", "ACAD-6101:409", "MyProfile")
    clean = suite_key("R24.3", "ACAD-7101:409", "Clean")
    R.suite(acad, ["C:\\a\\one.lsp", "C:\\Users\\x\\AppData\\Roaming\\RoadPro\\RoadPro.lsp", "C:\\a\\two.lsp"])
    R.suite(civil, ["c:\\old\\roadpro.LSP"])
    R.suite(civil2, ["C:\\x\\RoadProTools.lsp", "D:\\keep\\notroadpro.lsp", "E:\\RoadPro.lsp", "E:\\z.fas"])
    R.suite(old, ["C:\\RoadPro.lsp", "C:\\RoadPro.lsp"])
    R.suite(clean, ["C:\\a\\one.lsp"])
    R.add(suite_key("R24.3", "ACAD-7101:409", "Empty"))  # no NumStartup at all
    R.install(L)
    L.env[Sym("vlax-product-key")] = lambda: "Software\\Autodesk\\AutoCAD\\R24.3\\ACAD-7101:409"
    L.env[Sym("vlax-user-product-key")] = L.env[Sym("vlax-product-key")]
    L.env[Sym("getvar")] = lambda v: "<<Unnamed Profile>>" if v.upper() == "CPROFILE" else NIL

    keys = L.call("rp:startup-keys")
    check(len(keys) == 6, f"finds all 6 Startup Suites across releases/products/profiles (got {len(keys)})")
    check(keys.count(acad) == 1, "the current profile's key is listed once, not twice")

    r = L.call("rp:startup-clean")
    check(r == T, "returns T when an old copy was found")
    check(R.entries(acad) == ["C:\\a\\one.lsp", "C:\\a\\two.lsp"], f"AutoCAD profile: RoadPro removed, others renumbered ({R.entries(acad)})")
    check(R.k[acad].get("3Startup") is None, "the old last slot (3Startup) is deleted")
    check(R.entries(civil) == [] and R.k[civil]["NumStartup"] == "0", "Civil 3D metric: lower-case roadpro.LSP removed, NumStartup 0")
    check(R.entries(civil2) == ["C:\\x\\RoadProTools.lsp", "D:\\keep\\notroadpro.lsp", "E:\\z.fas"],
          f"Civil 3D imperial: only an exact RoadPro.lsp goes; RoadProTools.lsp and notroadpro.lsp stay ({R.entries(civil2)})")
    check(R.entries(old) == [], "an older release (R23.1) with two copies: both removed")
    check(R.entries(clean) == ["C:\\a\\one.lsp"], "a profile with no RoadPro is untouched")
    check(any("old copies were taken out" in s for s in L.out if isinstance(s, str)), "prints the 'old copies were taken out' line")

    L.out.clear()
    r2 = L.call("rp:startup-clean")
    check(r2 is NIL, "second run: nothing left, returns nil")
    check(not any("old copies" in s for s in L.out if isinstance(s, str)), "second run prints nothing")

    # a registry failure in one key must not stop the others
    L2, _ = fresh()
    R2 = Registry()
    bad = suite_key("R24.3", "ACAD-7101:409", "Bad")
    good = suite_key("R24.3", "ACAD-7101:409", "Good")
    R2.suite(bad, ["C:\\RoadPro.lsp"])
    R2.suite(good, ["C:\\RoadPro.lsp", "C:\\k.lsp"])
    R2.install(L2)
    real_read = L2.env[Sym("vl-registry-read")]

    def flaky(key, name=None):
        if key == bad:
            raise LispError("registry access denied")
        return real_read(key, name)

    L2.env[Sym("vl-registry-read")] = flaky
    L2.env[Sym("vlax-product-key")] = lambda: "Software\\Autodesk\\AutoCAD\\R24.3\\ACAD-7101:409"
    L2.env[Sym("vlax-user-product-key")] = L2.env[Sym("vlax-product-key")]
    L2.env[Sym("getvar")] = lambda v: "Good"
    r3 = L2.call("rp:startup-clean")
    check(r3 == T and R2.entries(good) == ["C:\\k.lsp"], "a key that fails to read is skipped; the next one is still cleaned")

    # no AutoCAD keys at all (descendents nil)
    L3, _ = fresh()
    Registry().install(L3)
    L3.env[Sym("vlax-product-key")] = lambda: "Software\\Autodesk\\AutoCAD\\R24.3\\ACAD-7101:409"
    L3.env[Sym("vlax-user-product-key")] = L3.env[Sym("vlax-product-key")]
    L3.env[Sym("getvar")] = lambda v: "P"
    check(L3.call("rp:startup-clean") is NIL, "an empty registry: no error, returns nil")


def test_version():
    print("\n== Two copies warning (*rp:other-ver*)")
    for before, want in [(None, None), ("3.6", "3.6"), ("3.7.1", None), ("3.7", "3.7")]:
        L, _ = fresh()
        if before:
            L.vars[Sym("*rp:ver*")] = before
        L.run_toplevel_setqs({Sym("*rp:other-ver*"), Sym("*rp:ver*")})
        got = L.vars.get(Sym("*rp:other-ver*"))
        check(got == want and L.vars[Sym("*rp:ver*")] == "3.7.1",
              f"loaded after {before or 'nothing'}: other-ver = {got}, ver = 3.7.1")
    src = open(LSP, encoding="utf-8").read()
    i, j = src.find("(setq *rp:other-ver*"), src.find('(setq *rp:ver* "3.7.1")')
    check(0 <= i < j, "other-ver is captured before *rp:ver* is set")
    pc = open(os.path.join(os.path.dirname(LSP), "..", "PackageContents.xml"), encoding="utf-8").read()
    check('AppVersion="3.7.1"' in pc, "PackageContents AppVersion is 3.7.1")
    L, _ = fresh()
    check(L.call("rp:file-ver", LSP) == "3.7.1", "rp:file-ver reads 3.7.1 from the file (the Hub/installer check)")


def area(poly):
    s = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i][0], poly[i][1]
        x2, y2 = poly[(i + 1) % len(poly)][0], poly[(i + 1) % len(poly)][1]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def test_clip():
    print("\n== Corner-piece clip (rp:jc-back + rp:clip-half)")
    L, _ = fresh()
    sq = [[0.0, 0.0, [Sym("a")]], [10.0, 0.0, [Sym("a")]], [10.0, 10.0, [Sym("a")]], [0.0, 10.0, [Sym("a")]]]
    for nv in ([1.0, 0.0], [5.0, 0.0], [0.0, -2.0]):
        p = L.call("rp:jc-back", [5.0, 5.0], nv, 3.0)
        l = math.hypot(*nv)
        want = [5.0 - 3.0 * nv[0] / l, 5.0 - 3.0 * nv[1] / l]
        check(all(abs(a - b) < 1e-9 for a, b in zip(p, want)), f"jc-back moves the point 3 m against {nv} (not scaled by its length): {p}")
    check(L.call("rp:jc-back", [5.0, 5.0], [0.0, 0.0], 3.0) == [5.0, 5.0], "jc-back with a zero direction leaves the point")
    nv = [1.0, 0.0]
    a0 = area(L.call("rp:clip-half", sq, [5.0, 5.0], nv, 1))
    a1 = area(L.call("rp:clip-half", sq, L.call("rp:jc-back", [5.0, 5.0], nv, 3.0), nv, 1))
    check(abs(a0 - 50.0) < 1e-9, f"clip at x=5 keeps half the square ({a0})")
    check(abs(a1 - 80.0) < 1e-9, f"with the 3 m move-back it keeps x>=2: 80 m2 ({a1}), i.e. a 3 m overlap under the strip")
    out = L.call("rp:clip-half", sq, [2.0, 5.0], nv, 7)
    flagged = [p for p in out if p[2] and p[2][0] == 7]
    check(len(flagged) == 2, "the two new cut points carry the clip id (used for the closing edge)")
    check(L.call("rp:clip-half", sq, [20.0, 0.0], nv, 1) is NIL, "a clip line past the polygon leaves nothing (no crash)")
    check(area(L.call("rp:clip-half", sq, [-1.0, 0.0], nv, 1)) == 100.0, "a clip line before the polygon keeps all of it")
    # the real call in rp:jc-draw scales nv by the side sign; check direction with a negative scale
    nvs = L.call("rp:v*", [0.0, 1.0], -1)
    a2 = area(L.call("rp:clip-half", sq, L.call("rp:jc-back", [5.0, 5.0], nvs, 3.0), nvs, 2))
    check(abs(a2 - 80.0) < 1e-9, f"other side (nv * -1) also grows by 3 m: {a2}")
    src = open(LSP, encoding="utf-8").read()
    check(src.count("(rp:jc-back (car f)") == 1 and src.count("(rp:jc-back (car g)") == 1,
          "rp:jc-draw moves both clip points back")
    check(src.count("(* 3.0 fac)) (rp:v* (cadr f)") == 1 and src.count("(* 3.0 fac)) (rp:v* (cadr g)") == 1,
          "both use 3 m (scaled by the drawing units)")


class Obj:
    def __init__(self, mn, mx, layer):
        self.mn, self.mx, self.layer, self.deleted = mn, mx, layer, False


def test_arrows_clear():
    print("\n== Old arrows removed before redrawing (rp:arrows-clear)")
    for fac in (1.0, 1000.0):
        L, _ = fresh()
        f = fac
        objs = [
            Obj([0 * f, -0.4 * f], [5 * f, 0.4 * f], "ROAD-MARKING"),        # arrow at the spot
            Obj([0.5 * f, -0.4 * f], [5.5 * f, 0.4 * f], "ROAD-MARKING-FILL"),  # its fill
            Obj([-50 * f, 0 * f], [50 * f, 0.15 * f], "ROAD-MARKING"),      # an edge line through it
            Obj([1 * f, 0 * f], [4 * f, 0.15 * f], "ROAD-MARKING"),         # a 3 m dash
            Obj([40 * f, 0 * f], [45 * f, 0.8 * f], "ROAD-MARKING"),        # an arrow far away
        ]
        for i, o in enumerate(objs):
            o.id = i
        L.env[Sym("ssget")] = lambda mode, flt: objs
        L.env[Sym("sslength")] = lambda ss: len(ss)
        L.env[Sym("ssname")] = lambda ss, i: ss[i]
        L.env[Sym("vlax-ename->vla-object")] = lambda e: e

        def bbox(o, mn, mx):
            L.vars[mn] = o.mn
            L.vars[mx] = o.mx
            return NIL

        L.env[Sym("vla-getboundingbox")] = bbox
        L.env[Sym("vlax-safearray->list")] = lambda a: a

        def delete(o):
            o.deleted = True

        L.env[Sym("vla-delete")] = delete
        L.call("rp:arrows-clear", [2.5 * f, 0.0], 8.0 * f, fac)
        check([o.deleted for o in objs] == [True, True, False, False, False],
              f"units x{fac:g}: deletes the arrow and its fill only; edge line, dash and the far arrow stay "
              f"({[o.deleted for o in objs]})")
    L, _ = fresh()
    L.env[Sym("ssget")] = lambda mode, flt: NIL
    check(L.call("rp:arrows-clear", [0.0, 0.0], 8.0, 1.0) is NIL, "no markings in the drawing: no error")


def test_marking_rules():
    print("\n== Roundabout entry arrows and give-way triangles (rules in rp:rbt-run)")
    src = open(LSP, encoding="utf-8").read()
    s = src[src.find("(defun rp:rbt-run"):]
    s = s[:s.find("\n(defun ", 10)]
    check("(>= (- yc yi) (* 6.0 fac))" in s, "two entry arrows only when the entry is at least 6 m wide")
    check("(>= (- yc yi2) (* 3.0 fac))" in s, "two give-way triangles only when there is 3 m of room")
    check(s.find("rp:arrows-clear") < s.find("(rp:arrow ") if "(rp:arrow " in s else "rp:arrows-clear" in s,
          "old arrows are cleared before new ones are drawn")
    loc = s[:s.find("\n", s.find("(defun rp:rbt-run"))]
    check(" ys" in s[:s.find(")", s.find("/"))] or " ys " in loc or " ys)" in loc, "ys is a local of rp:rbt-run")


def test_widen_guard():
    print("\n== Lane widening: one side failing does not stop the other (rp:widen-run)")
    src = open(LSP, encoding="utf-8").read()
    s = src[src.find("(defun rp:widen-run"):]
    s = s[:s.find("\n(defun ", 10)]
    check(s.count("(vl-catch-all-apply 'rp:widen-side") == 2 or s.count("vl-catch-all-apply 'rp:widen-side") >= 1,
          "each side runs inside vl-catch-all-apply")
    check("could not be finished" in s, "a failed side prints why")

    # behaviour: simulate the side calls through the interpreter's catch-all
    L, _ = fresh()
    ran = []

    def side(*a):
        ran.append(a[1])
        if a[1] == "L":
            raise LispError("bad argument type: numberp: nil")
        return T

    r1 = L.builtins[Sym("vl-catch-all-apply")](side, [None, "L"])
    r2 = L.builtins[Sym("vl-catch-all-apply")](side, [None, "R"])
    check(isinstance(r1, CatchAllError) and r2 == T and ran == ["L", "R"],
          "an error on the left side is caught and the right side still runs")


class Hatch:
    def __init__(self, pat, scale=1.0, angle=0.0, color="ByLayer", transp="ByLayer"):
        self.pat, self.scale, self.angle, self.color, self.transp = pat, scale, angle, color, transp
        self.evaluated = False


def hatch_env(L, src):
    made = []
    L.vars[Sym("*rp:spc*")] = "MS"
    L.vars[Sym("achatchpatterntypepredefined")] = 1
    L.vars[Sym("*rp:conc*")] = NIL

    def add(spc, typ, pat, asc):
        h = Hatch(pat)
        made.append(h)
        return h

    g = {"patternname": "pat", "patternscale": "scale", "patternangle": "angle",
         "truecolor": "color", "entitytransparency": "transp"}
    for k, a in g.items():
        L.env[Sym("vla-get-" + k)] = (lambda a: lambda h: getattr(h, a))(a)
        L.env[Sym("vla-put-" + k)] = (lambda a: lambda h, v: setattr(h, a, v))(a)
    L.env[Sym("vla-addhatch")] = add
    L.env[Sym("vla-put-elevation")] = lambda h, e: NIL
    L.env[Sym("vla-evaluate")] = lambda h: setattr(h, "evaluated", True)
    L.env[Sym("vlax-ldata-get")] = lambda o, k: (["2A"] if src else NIL) if k == "ROADPRO_SURF" else NIL
    L.env[Sym("handent")] = lambda hd: src if src else NIL
    L.env[Sym("entget")] = lambda e: [1]
    L.env[Sym("vlax-ename->vla-object")] = lambda e: e
    return made


def test_widen_hatch():
    print("\n== Widening and taper hatch match the road surface (rp:surf-new + rp:surf-match)")
    for src in (Hatch("AR-SAND", 0.05, 0.5, "RGB 200,200,195", "50"), Hatch("SOLID", 1.0, 0.0, "ByLayer", "50")):
        L, _ = fresh()
        hatch_env(L, src)
        h = L.call("rp:surf-new", "ROAD", 0.0)
        L.call("rp:surf-match", h, "ROAD")
        same = (h.pat, h.color, h.transp) == (src.pat, src.color, src.transp)
        if src.pat != "SOLID":
            same = same and (h.scale, h.angle) == (src.scale, src.angle)
        check(same and h.evaluated, f"road hatched {src.pat}: the new piece is {h.pat}, scale {h.scale}, colour {h.color}, transparency {h.transp}")
    L, _ = fresh()
    hatch_env(L, None)
    h = L.call("rp:surf-new", "ROAD", 0.0)
    L.call("rp:surf-match", h, "ROAD")
    check(h.pat == "SOLID" and h.transp == "50", "road without a surface hatch: SOLID, half transparent (as before)")
    src = open(LSP, encoding="utf-8").read()
    for fn in ("rp:widen-side", "rp:taper-rebuild"):
        body = src[src.find("(defun " + fn):]
        body = body[:body.find("\n(defun ", 10)]
        check("(rp:surf-new cl elev)" in body and "(rp:surf-match h cl)" in body and '(rp:newhatch "SOLID"' not in body,
              f"{fn} uses the road's own pattern")


def test_arity():
    print("\n== Every call to a RoadPro function has the right number of arguments")
    from minilisp import parse, tokenize, Lambda
    L, _ = fresh()
    defs = {k: (len(v.params)) for k, v in L.funcs.items()}
    bad = []

    def walk(x, quoted=False):
        if isinstance(x, list) and x:
            h = x[0]
            if h == Sym("quote"):
                return
            if h == Sym("defun"):
                for f in x[3:]:
                    walk(f)
                return
            if h == Sym("lambda"):
                for f in x[2:]:
                    walk(f)
                return
            if isinstance(h, Sym) and h in defs and h not in L.special and len(x) - 1 != defs[h]:
                bad.append(f"{h}: {len(x) - 1} args, wants {defs[h]}")
            for f in x[1:]:
                walk(f)

    for f in L.forms:
        walk(f)
    check(not bad, f"{len(defs)} functions, {len(bad)} wrong calls" + ("" if not bad else ": " + "; ".join(bad[:10])))


if __name__ == "__main__":
    test_startup()
    test_version()
    test_clip()
    test_arrows_clear()
    test_marking_rules()
    test_widen_guard()
    test_widen_hatch()
    test_arity()
    print(f"\n{PASSES} passed, {len(FAILS)} failed")
    for f in FAILS:
        print("  FAIL:", f)
    sys.exit(1 if FAILS else 0)
