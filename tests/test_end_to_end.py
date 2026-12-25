"""ppm itself against a pretend GitHub that runs the real validate.py and build_index.py on a real git repository.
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
cfg.update(repo="team/pkgs", github_client_id="Iv1.test", maintainers=[], review="new")
write(os.path.join(REPO, "registry.json"), json.dumps(cfg))
subprocess.run(["git", "init", "-q", "-b", "main", REPO], check=True)
git("config", "core.autocrlf", "false")
subprocess.run([sys.executable, "-I", "tools/build_index.py"], cwd=REPO, check=True, capture_output=True)
git("add", "-A"); git("commit", "-qm", "start")


def server(login, port):
    p = subprocess.Popen(["node", os.path.join(HERE, "tests", "fake_github.js"), REPO, str(port), login], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    servers.append(p); p.stdout.readline()
    import threading; threading.Thread(target=lambda: [None for _ in p.stdout], daemon=True).start()
    return p


def person(login, port):
    home = os.path.join(T, "home " + login)
    for d in ("Local", "Roaming"): os.makedirs(os.path.join(home, d))
    u = "http://127.0.0.1:%d" % port
    return dict(os.environ, LOCALAPPDATA=os.path.join(home, "Local"), APPDATA=os.path.join(home, "Roaming"), PPM_REGISTRY=u + "/raw",
                PPM_GITHUB_API=u, PPM_GITHUB_WEB=u, PPM_NO_BROWSER="1", PPM_PUBLISH_WAIT="16", PINECONE_NO_UPDATE_CHECK="1")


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
    c, o = ppm(alice, lib, "publish", say="yes\n"); check("a new package waits for a person", c == 0 and "a person looks at it" in o, o)
    c, o = ppm(alice, lib, "info", "kind-math"); check("and is not public yet", c != 0, o)
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/test/accept/1" % PORT, headers={"Authorization": "Bearer gho_faketoken123"})).read()

    game = os.path.join(T, "my game"); os.makedirs(game)
    write(os.path.join(game, "main.pnc"), 'include("pinecone.h");\ninclude("kind-math");\nint main() {\n    print(double_it(21));\n    return 0;\n}\n')
    bob = person("bob", PORT)
    r = subprocess.run([EXE, "main.pnc"], cwd=game, env=bob, capture_output=True, text=True); check("a missing package says how to get it", "ppm install kind-math" in r.stdout + r.stderr, r.stdout + r.stderr)
    c, o = ppm(bob, game, "search", "kind"); check("accepted: found by somebody else", c == 0 and "kind-math" in o, o)
    c, o = ppm(bob, game, "install", "kind-math"); check("installed without an account", c == 0 and "1 installed" in o, o)
    check("the private file did not travel", not os.path.exists(os.path.join(game, "pnc_modules", "kind-math", ".env")))
    r = subprocess.run([EXE, "main.pnc"], cwd=game, env=bob, capture_output=True, text=True); check("used in a program", r.stdout.strip() == "42", r.stdout + r.stderr)

    package("kind-math", "1.1.0", "int double_it(int n) {\n    return n * 2;\n}\nint triple_it(int n) {\n    return n * 3;\n}\n")
    c, o = ppm(alice, lib, "publish", "--yes"); check("the owner's update goes straight through", c == 0 and "Published kind-math@1.1.0" in o, o)
    c, o = ppm(alice, lib, "publish", "--yes"); check("a version cannot be replaced", c != 0 and "already published" in o, o)
    c, o = ppm(bob, game, "update"); check("update brings it", c == 0 and "1.1.0" in o, o)
    bad = package("bad-lib", "1.0.0", "int f() {\n    return 1;\n}\n"); write(os.path.join(bad, "run.exe"), b"MZ", "wb")
    c, o = ppm(alice, bad, "publish", "--yes"); check("a program inside is refused, with the reason", c != 0 and "run.exe" in o and "not allowed" in o, o)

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
