#!/usr/bin/env python3
"""Static checks for RoadPro.lsp (runs in CI; needs only Python 3).

AutoCAD cannot run in CI, so this catches the mistakes that are easy to make
in a 9,000-line AutoLISP file before anyone loads it:

  1. brackets balance and every string is closed
  2. no function is defined twice (the second silently wins)
  3. every called function is defined, an AutoLISP / Visual LISP built-in,
     or an ActiveX method (vla- / vlax- / vlr-)
  4. no variable leaks: every (setq x ...) inside a defun sets an argument,
     a local (after "/") or a *starred* global
  5. every function named in a dialog action_tile string or a reactor list
     exists

Usage:  python3 tools/check_lisp.py [path/to/RoadPro.lsp]
Exit code 0 = clean, 1 = problems found (listed).
"""
import re
import sys

BUILTINS = set("""
+ - * / = /= < > <= >= ~ 1+ 1- abs acad_colordlg acad_strlsort action_tile add_list alert alloc and angle angtof
angtos append apply arx arxload arxunload ascii assoc atan atof atoi atom atoms-family autoarxload autoload boole
boundp caar cadar caddr cadddr cadr car cdar cddr cdddr cdr chr client_data_tile close command command-s cond cons
cos cvunit defun defun-q dictadd dictnext dictremove dictrename dictsearch dimx_tile dimy_tile distance distof
done_dialog end_image end_list entdel entget entlast entmake entmakex entmod entnext entsel entupd eq equal eval
exit exp expand expt fill_image findfile findtrustedfile fix float foreach function gc gcd get_attr get_tile getangle
getcfg getcname getcorner getdist getenv getfiled getint getkword getorient getpoint getpropertyvalue getreal
getstring getvar graphscr grclear grdraw grread grtext grvecs handent help if initcommandversion initdget initget
inters itoa lambda last layoutlist length list listp load load_dialog log logand logior lsh mapcar max mem member
menucmd menugroup min minusp mode_tile namedobjdict nentsel nentselp new_dialog not nth null numberp open or osnap
polar prin1 princ print progn prompt quit quote read read-char read-line redraw regapp rem repeat reverse rtos set
set_tile setcfg setenv setfunhelp setpropertyvalue setq setvar setview sin slide_image snvalid sqrt ssadd ssdel
ssget ssgetfirst sslength ssmemb ssname ssnamex sssetfirst start_dialog start_image start_list startapp strcase
strcat strlen subst substr tablet tblnext tblobjname tblsearch term_dialog terpri textbox textpage textscr trace
trans type unload_dialog untrace vector_image ver wcmatch while write-char write-line xdroom xdsize zerop
vl-acad-defun vl-acad-undefun vl-bb-ref vl-bb-set vl-catch-all-apply vl-catch-all-error-message
vl-catch-all-error-p vl-cmdf vl-consp vl-directory-files vl-doc-export vl-doc-import vl-doc-ref vl-doc-set
vl-every vl-exit-with-error vl-exit-with-value vl-file-copy vl-file-delete vl-file-directory-p vl-file-rename
vl-file-size vl-file-systime vl-filename-base vl-filename-directory vl-filename-extension vl-filename-mktemp
vl-get-resource vl-list* vl-list->string vl-list-length vl-load-all vl-load-com vl-load-reactors vl-member-if
vl-member-if-not vl-mkdir vl-position vl-prin1-to-string vl-princ-to-string vl-propagate vl-registry-delete
vl-registry-descendents vl-registry-read vl-registry-write vl-remove vl-remove-if vl-remove-if-not vl-some vl-sort
vl-sort-i vl-string->list vl-string-elt vl-string-left-trim vl-string-mismatch vl-string-position
vl-string-right-trim vl-string-search vl-string-subst vl-string-translate vl-string-trim vl-symbol-name
vl-symbol-value vl-symbolp vl-unload-vlx vl-vbaload vl-vbarun vl-vlx-loaded-p
""".split())

# special forms whose first argument is not a call
NOT_CALLS = {"quote", "function"}


def tokenize(src):
    toks, i, n, line = [], 0, len(src), 1
    while i < n:
        c = src[i]
        if c == "\n":
            line += 1; i += 1
        elif c in " \t\r":
            i += 1
        elif c == ";":
            if src.startswith(";|", i):
                j = src.find("|;", i + 2)
                if j < 0:
                    raise SyntaxError(f"line {line}: block comment ;| not closed")
                line += src.count("\n", i, j); i = j + 2
            else:
                j = src.find("\n", i); i = n if j < 0 else j
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            if j >= n:
                raise SyntaxError(f"line {line}: string not closed")
            toks.append(("s", src[i + 1:j], line)); line += src.count("\n", i, j); i = j + 1
        elif c in "()'":
            toks.append((c, c, line)); i += 1
        else:
            j = i
            while j < n and src[j] not in ' \t\r\n()";':
                j += 1
            toks.append(("a", src[i:j], line)); i = j
    return toks


def parse(toks):
    pos, forms, stack = 0, [], []
    cur = forms
    for t in toks:
        if t[0] == "(":
            node = ("L", [], t[2]); cur.append(node); stack.append(cur); cur = node[1]
        elif t[0] == ")":
            if not stack:
                raise SyntaxError(f"line {t[2]}: extra closing bracket")
            cur = stack.pop()
        elif t[0] == "'":
            cur.append(("Q", None, t[2]))      # marker: next item is quoted
        else:
            cur.append(t)
    if stack:
        opener = stack[-1][-1][2] if stack[-1] else 0
        raise SyntaxError(f"missing closing bracket (a form opened near line {opener} is never closed)")
    return forms


def items(lst):
    """children with quote markers applied: yields (quoted, node)"""
    q = False
    for x in lst:
        if x[0] == "Q":
            q = True; continue
        yield q, x
        q = False


def main(path):
    src = open(path, encoding="latin-1").read()
    errors = []
    try:
        forms = parse(tokenize(src))
    except SyntaxError as e:
        print(f"{path}: {e}"); return 1

    defs, calls, strings = {}, [], []

    def walk(node, fn):
        if node[0] == "s":
            strings.append(node); return
        if node[0] != "L" or not node[1]:
            return
        kids = list(items(node[1]))
        q0, head = kids[0]
        if not q0 and head[0] == "a":
            name = head[1].lower()
            if name == "defun" and len(kids) > 2:
                fname = kids[1][1][1].lower()
                if fname in defs:
                    errors.append(f"line {node[2]}: {fname} is defined twice (also line {defs[fname][2]})")
                defs[fname] = node
                check_locals(node, fname)
                for _, k in kids[3:]:
                    walk(k, fname)
                return
            if name == "cond":
                for _, cl in kids[1:]:
                    if cl[0] == "L":
                        for q, k in items(cl[1]):
                            if not q:
                                walk(k, fn)
                return
            if name == "lambda":
                for q, k in kids[2:]:
                    if not q:
                        walk(k, fn)
                return
            if name in NOT_CALLS:
                if len(kids) > 1 and kids[1][1][0] == "L":
                    walk(kids[1][1], fn)
                return
            if re.match(r"^[-+]?[\d.]+(e[-+]?\d+)?$", name):
                errors.append(f"line {node[2]}: a list starts with the number {name} but is not quoted")
            else:
                calls.append((name, node[2]))
        for q, k in kids:
            if not q:
                walk(k, fn)

    def check_locals(node, fname):
        kids = [k for _, k in items(node[1])]
        args = [a[1].lower() for a in kids[2][1]] if kids[2][0] == "L" else []
        bound = set(a for a in args if a != "/")

        def w(x, b):
            if x[0] != "L" or not x[1]:
                return
            ks = list(items(x[1]))
            q0, h = ks[0]
            if not q0 and h[0] == "a":
                hn = h[1].lower()
                if hn == "setq":
                    for k in range(1, len(ks), 2):
                        v = ks[k][1]
                        if v[0] == "a" and v[1].lower() not in b and not v[1].startswith("*"):
                            errors.append(f"line {x[2]}: {fname} sets '{v[1]}' without declaring it local "
                                          f"(add it after the / in the defun, or name a global *rp:...*)")
                if hn == "lambda" and len(ks) > 1 and ks[1][1][0] == "L":
                    nb = set(b) | {y[1].lower() for y in ks[1][1][1] if y[0] == "a"}
                    for _, y in ks[2:]:
                        w(y, nb)
                    return
                if hn == "quote":
                    return
            for q, y in ks:
                if not q:
                    w(y, b)

        for k in kids[3:]:
            w(k, bound)

    for f in forms:
        walk(f, None)

    for name, line in calls:
        if (name in defs or name in BUILTINS or name.startswith(("vla-", "vlax-", "vlr-", "acet-", "c:"))):
            continue
        errors.append(f"line {line}: call to {name}, which is not defined")

    # functions named inside action_tile strings and reactor callback lists
    for s in re.findall(r'\(action_tile\s+"[^"]*"\s+"((?:[^"\\]|\\.)*)"', src):
        for fn in re.findall(r"\((rp:[\w:-]+)", s):
            if fn.lower() not in defs:
                errors.append(f"action_tile calls {fn}, which is not defined")
    for fn in re.findall(r"\(:vlr-\w+\s*\.\s*([\w:-]+)\)", src):
        if fn.lower() not in defs:
            errors.append(f"reactor callback {fn} is not defined")

    for e in errors:
        print(f"{path}: {e}")
    print(f"{path}: {len(defs)} functions, {len(calls)} calls checked, "
          f"{'OK' if not errors else str(len(errors)) + ' problem(s)'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "plugin/RoadPro.bundle/Contents/RoadPro.lsp"))
