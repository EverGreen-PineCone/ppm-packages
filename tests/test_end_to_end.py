"""ppm itself against a pretend GitHub that runs the real tools/publish.py on a real git repository.
   python tests/test_end_to_end.py <PineCone.exe>          (needs git, node and python)"""
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request
EXE = os.path.abspath(sys.argv[1]); HERE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
T = tempfile.mkdtemp(prefix="ppm e2e "); passed = failed = 0; servers = []


def check(name, ok, detail=""):
    global passed, failed
    if ok: passed += 1
    else: failed += 1; print("FAIL", name, "\n   ", str(detail)[-900:])


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8", "newline": "\n"})) as f: f.write(text)


def git(*a): subprocess.run(["git", "-C", REPO, "-c", "user.name=t", "-c", "user.email=t@t"] + list(a), check=True, capture_output=True)


REPO = os.path.join(T, "repo"); PORT = 18765
shutil.copytree(HERE, REPO, ignore=shutil.ignore_patterns(".git", "packages", "index.json", "__pycache__"))
cfg = json.load(open(os.path.join(REPO, "registry.json"), encoding="utf-8"))
cfg.update(repo="team/pkgs", github_client_id="Iv1.test")
write(os.path.join(REPO, "registry.json"), json.dumps(cfg))
subprocess.run(["git", "init", "-q", "-b", "main", REPO], check=True)
git("config", "core.autocrlf", "false")
subprocess.run([sys.executable, "-I", "tools/build_index.py"], cwd=REPO, check=True, capture_output=True)
git("add", "-A"); git("commit", "-qm", "start")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", os.path.join(T, "online.git")], check=True)
git("remote", "add", "origin", os.path.join(T, "online.git")); git("push", "-q", "origin", "main")


NUMBER = {"alice": 1, "bob": 2, "mallory": 3}


def state(port): return json.load(urllib.request.urlopen("http://127.0.0.1:%d/test/log" % port))


def server(login, port):
    p = subprocess.Popen(["node", os.path.join(HERE, "tests", "fake_github.js"), REPO, str(port), login, str(NUMBER[login])], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    servers.append(p); p.stdout.readline()
    import threading; threading.Thread(target=lambda: [None for _ in p.stdout], daemon=True).start()
    return p


def person(login, port):
    home = os.path.join(T, "home " + login)
    for d in ("Local", "Roaming"): os.makedirs(os.path.join(home, d))
    u = "http://127.0.0.1:%d" % port
    return dict(os.environ, LOCALAPPDATA=os.path.join(home, "Local"), APPDATA=os.path.join(home, "Roaming"), PPM_REGISTRY=u + "/raw",
                PPM_GITHUB_API=u, PPM_GITHUB_WEB=u, PPM_NO_BROWSER="1", PPM_PUBLISH_WAIT="40", PINECONE_NO_UPDATE_CHECK="1")


def ppm(env, cwd, *a, say=""):
    r = subprocess.run([EXE, "ppm"] + list(a), cwd=cwd, env=env, input=say, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    return r.returncode, r.stdout + r.stderr


def package(name, version, code, deps=()):
    d = os.path.join(T, "src", name); shutil.rmtree(d, ignore_errors=True)
    write(os.path.join(d, "package.json"), json.dumps({"name": name, "version": version, "description": "Test " + name, "author": "x", "license": "MIT", "entry_point": "main.pnc", "dependencies": list(deps)}))
    write(os.path.join(d, "main.pnc"), code)
    return d


try:
    server("alice", PORT); alice = person("alice", PORT)
    lib = package("kind-math", "1.0.0", "int double_it(int n) {\n    return n * 2;\n}\n")
    write(os.path.join(lib, ".env"), "SECRET=1")
    c, o = ppm(alice, lib, "search"); check("search in an empty registry", c == 0, o)
    c, o = ppm(alice, lib, "publish"); check("publish needs a login", c != 0 and "not logged in" in o, o)
    c, o = ppm(alice, lib, "login"); check("login with a code", c == 0 and "ABCD-1234" in o and "Logged in as alice" in o, o)
    c, o = ppm(alice, lib, "publish", say="no\n"); check("answering no publishes nothing", c != 0 and "Nothing was published" in o and "main.pnc" in o, o)
    check("the private file is left out and named", "looks private): .env" in o, o)
    c, o = ppm(alice, lib, "publish", say="yes\n"); check("a new package is added at once", c == 0 and "Published kind-math@1.0.0" in o, o)
    st = state(PORT); check("nothing is left behind, and only a gist and an issue were made", st["gists"] == 0 and
                            {x for x in st["log"] if not x.startswith("GET") and "/login/" not in x} == {"POST /gists", "DELETE /gists/" + "1".rjust(32, "a"), "POST /repos/team/pkgs/issues"}, st)

    game = os.path.join(T, "my game"); os.makedirs(game)
    write(os.path.join(game, "main.pnc"), 'include("pinecone.h");\ninclude("kind-math");\nint main() {\n    print(double_it(21));\n    return 0;\n}\n')
    bob = person("bob", PORT)
    r = subprocess.run([EXE, "main.pnc"], cwd=game, env=bob, capture_output=True, text=True); check("a missing package says how to get it", "ppm install kind-math" in r.stdout + r.stderr, r.stdout + r.stderr)
    c, o = ppm(bob, game, "search", "kind"); check("found by somebody else", c == 0 and "kind-math" in o, o)
    c, o = ppm(bob, game, "install", "kind-math"); check("installed without an account", c == 0 and "1 installed" in o, o)
    check("the private file did not travel", not os.path.exists(os.path.join(game, "pnc_modules", "kind-math", ".env")))
    r = subprocess.run([EXE, "main.pnc"], cwd=game, env=bob, capture_output=True, text=True); check("used in a program", r.stdout.strip() == "42", r.stdout + r.stderr)

    package("kind-math", "1.1.0", "int double_it(int n) {\n    return n * 2;\n}\nint triple_it(int n) {\n    return n * 3;\n}\n")
    c, o = ppm(alice, lib, "publish", "--yes"); check("the owner's update goes straight through", c == 0 and "Published kind-math@1.1.0" in o, o)
    c, o = ppm(alice, lib, "publish", "--yes"); check("a version cannot be replaced", c != 0 and "already published" in o, o)
    c, o = ppm(bob, game, "update"); check("update brings it", c == 0 and "1.1.0" in o, o)
    bad = package("bad-lib", "1.0.0", "int f() {\n    return 1;\n}\n"); write(os.path.join(bad, "run.exe"), b"MZ", "wb")
    c, o = ppm(alice, bad, "publish", "--yes"); check("a program inside is refused, with the reason", c != 0 and "run.exe" in o and "not allowed" in o and state(PORT)["gists"] == 0, o)

    home = os.path.join(alice["LOCALAPPDATA"]); saved = [os.path.join(d, f) for d, _, fs in os.walk(T) for f in fs if f == "ppm-auth.json"]
    check("one saved login", len(saved) == 1, saved)
    def change(**k): a = json.load(open(saved[0], encoding="utf-8")); a.update(k); write(saved[0], json.dumps(a)); return a
    old = change(expires=time.time() - 5)["token"]; big = package("big-lib", "1.0.0", "int f() {\n    return 1;\n}\n"); write(os.path.join(big, "noise.bin"), os.urandom(10 * 1024 * 1024 - 20000), "wb")
    c, o = ppm(alice, big, "publish", "--yes"); check("a login that ran out is renewed, and nearly 10 MB arrives", c == 0 and "Published big-lib" in o and json.load(open(saved[0], encoding="utf-8"))["token"] != old, o)
    write(os.path.join(big, "more.bin"), os.urandom(100000), "wb"); c, o = ppm(alice, big, "publish", "--yes"); check("over 10 MB is refused", c != 0, o)
    urllib.request.urlopen("http://127.0.0.1:%d/test/revoke" % PORT).read(); change(expires=time.time() - 5)
    c, o = ppm(alice, big, "publish", "--yes"); check("a login that can't be renewed says what to do", c != 0 and "Your login ran out. Run:  ppm login" in o, o)
    change(client="other"); c, o = ppm(alice, big, "publish", "--yes"); check("a login for another list is not used", c != 0 and "not for this list" in o, o)


    server("mallory", PORT + 1); mallory = person("mallory", PORT + 1)
    ppm(mallory, lib, "login"); package("kind-math", "2.0.0", "int double_it(int n) {\n    return 0;\n}\n")
    c, o = ppm(mallory, lib, "publish", "--yes"); check("somebody else's package is safe", c != 0 and "belongs to someone else" in o, o)
    a = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(REPO, "packages")) for f in fs if f.endswith("1.1.0.tar.gz")][0]
    write(a, b"changed", "wb"); shutil.rmtree(os.path.join(game, "pnc_modules")); ppm(bob, game, "clean")
    c, o = ppm(bob, game, "install"); check("a changed file is not installed", c != 0 and "Checksum" in o, o)
    c, o = ppm(alice, lib, "logout"); check("logout", c == 0 and ppm(alice, lib, "whoami")[0] != 0, o)
finally:
    for p in servers: p.kill()
    shutil.rmtree(T, ignore_errors=True)
print("end to end: %d passed, %d failed" % (passed, failed)); sys.exit(1 if failed else 0)
