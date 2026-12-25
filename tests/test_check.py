"""The rules in tools/check.py, and two people publishing at the same moment.     python tests/test_check.py"""
import base64, hashlib, http.server, io, json, os, shutil, subprocess, sys, tarfile, tempfile, threading
HERE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..")); sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(HERE, "tools"))
import check
results = []
ALICE, BOB = ("alice", 1), ("bob", 2)


def tar(files, extra=()):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for n, data in files.items():
            ti = tarfile.TarInfo(n); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
        for ti in extra: tf.addfile(ti)
    return buf.getvalue()


def pack(name="my-lib", version="1.0.0", files=None, extra=(), drop=(), **more):
    pj = {"name": name, "version": version, "license": "MIT", "entry_point": "main.pnc", **more}
    f = {"package.json": json.dumps(pj).encode(), "main.pnc": b"int f() { return 1; }", **(files or {})}
    return tar({k: v for k, v in f.items() if k not in drop}, extra)


def put(root, name, version, owners):
    d = os.path.join(root, "packages", name); os.makedirs(d, exist_ok=True); a = pack(name, version)
    open(os.path.join(d, "%s-%s.tar.gz" % (name, version)), "wb").write(a)
    json.dump({"name": name, "version": version, "sha256": hashlib.sha256(a).hexdigest(), "license": "MIT"}, open(os.path.join(d, version + ".json"), "w"))
    json.dump({"owners": owners}, open(os.path.join(d, "owners.json"), "w"))


def report(label, ok, detail=""):
    results.append(ok)
    if not ok: print("FAIL", label, detail)


def bad(label, archive, contains, who=ALICE):
    errs, found = check.check(LIST, archive, *who)
    report(label, found is None and any(contains in e for e in errs), errs)


def good(label, archive, who=ALICE, **want):
    errs, found = check.check(LIST, archive, *who)
    report(label, not errs and all(found["meta"].get(k) == v for k, v in want.items()), errs or found)
    return found


T = tempfile.mkdtemp(); LIST = os.path.join(T, "list")
put(LIST, "base-lib", "1.0.0", [{"id": 2, "name": "bob"}])
f = good("new package", pack(description="Nice", category="math"), name="my-lib", version="1.0.0", published_by="alice", description="Nice", category="math", entry="main.pnc", license="MIT")
report("belongs to its sender", f["owners"] == [{"id": 1, "name": "alice"}], f)
good("new version by its owner", pack("base-lib", "1.1.0"), BOB)
f = good("the owner has a new user name", pack("base-lib", "1.1.0"), ("robert", 2)); report("and it is noted", f["owners"] == [{"id": 2, "name": "robert"}], f)
bad("somebody took the owner's old user name", pack("base-lib", "1.1.0"), "belongs to somebody else", ("bob", 99))
bad("somebody else's package", pack("base-lib", "1.1.0"), "belongs to somebody else")
bad("same version again", pack("base-lib", "1.0.0", {"x.pnc": b"1"}), "already published", BOB)
bad("nearly the same name", pack("Base_Lib"), "too close")
bad("nearly the same name, other case", pack("BASE-LIB"), "too close")
good("with a dependency", pack(dependencies=["base-lib@^1.0.0"]), dependencies=["base-lib@^1.0.0"])
bad("unknown dependency", pack(dependencies=["ghost@1.0.0"]), "not in the list")
bad("odd dependency text", pack(dependencies=["base-lib@; rm"]), "every dependency")
bad("path out of the folder", pack(files={"../evil.pnc": b"x"}), "unsafe path")
bad("absolute path", pack(files={"/etc/x": b"x"}), "unsafe path")
link = tarfile.TarInfo("link"); link.type = tarfile.SYMTYPE; link.linkname = "/etc/passwd"
bad("link", pack(extra=[link]), "link or special")
for ext in ("exe", "EXE", "dll", "bat", "sh", "js", "ps1"): bad("program ." + ext, pack(files={"run." + ext: b"MZ"}), "not allowed")
bad("program hidden by a dot", pack(files={"run.exe.": b"MZ"}), "unsafe path")
bad("program hidden by a space", pack(files={"run.exe ": b"MZ"}), "unsafe path")
bad("hidden stream", pack(files={"main.pnc:x.exe": b"MZ"}), "unsafe path")
bad("Windows device name", pack(files={"lib/NUL.pnc": b"x"}), "unsafe path")
bad("same file twice, other case", pack(files={"MAIN.pnc": b"x"}), "twice")
bad("second package.json behind ./", pack(files={"./package.json": b"{}"}), "twice")
good(".package.json is an ordinary file", pack(files={".package.json": b"{}"}))
bad("no licence", pack(license=""), "license")
bad("licence is not text", pack(license=["MIT"]), "license")
bad("no entry file", pack(entry_point="nope.pnc"), "Entry file")
bad("no package.json", pack(drop=("package.json",)), "no package.json")
bad("package.json is not JSON", tar({"package.json": b"{", "main.pnc": b""}), "not valid JSON")
bad("package.json is a list", tar({"package.json": b"[]", "main.pnc": b""}), "must be an object")
bad("not an archive", b"hello", "not a valid")
bad("cut-off archive", pack(files={"a.txt": os.urandom(5000)})[:3000], "not a valid")
bad("terminal codes in the description", pack(description="nice\x1b[2Jlib"), "one line of plain text")
bad("description is not text", pack(description=["x"]), "one line of plain text")
for v in ("1.0", "x", "1.0.0-", "1.0.0/../../x", "1.0.0-a.", 1): bad("version %r" % v, pack(version=v), "not a valid version")
for n in ("../x", "a/b", "", "a b", ".git", "x..y", "con", "a.", 5, "é"): bad("name %r" % n, pack(name=n), "not a valid package name")
bad("odd user name", pack(), "not a valid GitHub", ("al ice;rm", 1))
bad("too large", os.urandom(check.MAX_ARCHIVE_BYTES + 1), "the limit is")
bad("unpacks to too much", pack(files={"zeros.txt": bytes(51 * 1024 * 1024)}), "too much")

# ---- tools/publish.py on a real repository
def git(where, *a): return subprocess.run(["git", "-C", where, "-c", "user.name=t", "-c", "user.email=t@t"] + list(a), check=True, capture_output=True, text=True).stdout.strip()
GISTS = {}
class Gist(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        data = GISTS.get(self.path); self.send_response(200 if data is not None else 404); self.end_headers(); self.wfile.write(data or b"")
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gist); threading.Thread(target=srv.serve_forever, daemon=True).start()
ONLINE, W = os.path.join(T, "online.git"), os.path.join(T, "w")
shutil.copytree(HERE, W, ignore=shutil.ignore_patterns(".git", "packages", "__pycache__", "old*"))
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", ONLINE], check=True); subprocess.run(["git", "init", "-q", "-b", "main", W], check=True)
git(W, "config", "core.autocrlf", "false"); git(W, "add", "-A"); git(W, "commit", "-qm", "start"); git(W, "remote", "add", "origin", ONLINE); git(W, "push", "-q", "origin", "main")


def clone(name):
    d = os.path.join(T, name); subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=false", ONLINE, d], check=True, capture_output=True); return d


def start(folder, archive, who, body=None, n=1, sha=None):
    gist = hashlib.md5(archive + who[0].encode()).hexdigest(); text = base64.b64encode(archive); size = len(text) // n + 1
    for i in range(n): GISTS["/%s/%s/raw/part%d.txt" % (who[0], gist, i + 1)] = text[i * size:(i + 1) * size]
    body = body if body is not None else "Sent.\r\n\r\ngist: %s\r\nparts: %d\r\nsha256: %s\r\n" % (gist, n, sha or hashlib.sha256(archive).hexdigest())
    env = dict(os.environ, BODY=body, LOGIN=who[0], USER_ID=str(who[1]), PPM_GISTS="http://127.0.0.1:%d" % srv.server_port)
    return subprocess.Popen([sys.executable, "-I", "tools/publish.py"], cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def publish(*a, **k): return start(W, *a, **k).communicate()[0]


o = publish(pack("first", files={"a.bin": os.urandom(300000)}), ALICE, n=3); report("published, in three parts", o.startswith("PUBLISHED: first 1.0.0"), o)
who = git(ONLINE, "log", "-1", "--format=%an %ae %cn %ce", "main"); report("no private address in the history", who == "alice 1+alice@users.noreply.github.com ppm-packages ppm-packages@users.noreply.github.com", who)
idx = json.loads(git(ONLINE, "show", "main:index.json")); report("in the index", idx["packages"]["first"]["owner_ids"] == [1] and "first" in git(ONLINE, "show", "main:PACKAGES.md"), idx)
before = git(ONLINE, "rev-parse", "main")
for label, args, want in (("wrong checksum", dict(sha="0" * 64), "damaged"), ("an ordinary issue", dict(body="Hello, I have a question"), "holds no package"),
                          ("an address instead of a gist", dict(body="gist: http://evil/x\nparts: 1\nsha256: " + "0" * 64), "holds no package")):
    o = publish(pack("second"), BOB, **args); report(label, o.startswith("PUBLISH REJECTED") and want in o, o)
o = publish(pack("second", files={"@somebody [x](http://y) `.exe": b"MZ"}), BOB); report("a name can't call anybody", all(l.startswith("    ") for l in o.splitlines()[2:]) and "PUBLISH REJECTED" in o, o)
report("nothing of that was stored", git(ONLINE, "rev-parse", "main") == before)
ps = [start(clone("c%d" % i), pack("same-time-%d" % i), ("user%d" % i, 10 + i)) for i in range(4)]
outs = [p.communicate() for p in ps]; idx = json.loads(git(ONLINE, "show", "main:index.json"))["packages"]
report("four people at the same moment", all(o.startswith("PUBLISHED") for o, _ in outs) and all("same-time-%d" % i in idx for i in range(4)), outs)
ps = [start(os.path.join(T, "c%d" % i), pack("wanted", files={"n.txt": b"%d" % i}), ("user%d" % i, 10 + i)) for i in range(3)]
outs = [p.communicate()[0] for p in ps]; report("the same name at the same moment: one gets it", sum(o.startswith("PUBLISHED") for o in outs) == 1 and sum("belongs to somebody else" in o for o in outs) == 2, outs)
srv.shutdown()
shutil.rmtree(T, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
print("%d/%d passed" % (sum(results), len(results))); sys.exit(0 if all(results) else 1)
