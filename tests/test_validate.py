import hashlib, io, json, os, subprocess, sys, tarfile, tempfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import validate

def git(repo, *a):
    subprocess.run(["git", "-C", repo] + list(a), check=True, capture_output=True)

def make_tar(files, extra=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for n, data in files.items():
            ti = tarfile.TarInfo(n); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
        for ti in (extra or []):
            tf.addfile(ti)
    return buf.getvalue()

def pkg_files(name, ver, lic="MIT", deps=None, extra_files=None, entry="main.pnc"):
    pj = {"name": name, "version": ver, "license": lic, "entry_point": entry}
    if deps: pj["dependencies"] = deps
    f = {"package.json": json.dumps(pj).encode(), "main.pnc": b"function main(){}"}
    f.update(extra_files or {})
    return f

def write_pkg(repo, name, ver, author, tar=None, meta_over=None, owners=None, files=None):
    d = os.path.join(repo, "packages", name); os.makedirs(d, exist_ok=True)
    tar = tar if tar is not None else make_tar(files or pkg_files(name, ver))
    open(os.path.join(d, "%s-%s.tar.gz" % (name, ver)), "wb").write(tar)
    meta = {"name": name, "version": ver, "license": "MIT", "sha256": hashlib.sha256(tar).hexdigest(),
            "size": len(tar), "published_by": author, "dependencies": [], "entry": "main.pnc"}
    meta.update(meta_over or {})
    json.dump(meta, open(os.path.join(d, ver + ".json"), "w"))
    if owners is not None:
        json.dump({"owners": owners}, open(os.path.join(d, "owners.json"), "w"))

def run(label, expect_ok, setup, author="alice", contains=None):
    repo = tempfile.mkdtemp()
    try:
        git(repo, "init", "-q", "-b", "main"); git(repo, "config", "user.email", "t@t"); git(repo, "config", "user.name", "t")
        os.makedirs(os.path.join(repo, "packages"))
        write_pkg(repo, "base-lib", "1.0.0", "bob", owners=["bob"])
        git(repo, "add", "-A"); git(repo, "commit", "-qm", "base")
        base = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"]).decode().strip()
        git(repo, "checkout", "-qb", "pr"); setup(repo); git(repo, "add", "-A"); git(repo, "commit", "-qm", "pr", "--allow-empty")
        errs = validate.validate(repo, base, "pr", author)
        ok = (not errs) == expect_ok and (contains is None or any(contains in e for e in errs))
        print(("PASS " if ok else "FAIL ") + label + ("" if ok else "  -> %s" % errs))
        return ok
    finally:
        shutil.rmtree(repo, ignore_errors=True)

def on_windows_rm(f, p, e): os.chmod(p, 0o700); f(p)
results = []
R = results.append
R(run("valid new package", True, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"])))
R(run("valid new version by owner", True, lambda r: write_pkg(r, "base-lib", "1.1.0", "bob"), author="bob"))
R(run("valid with dependency", True, lambda r: write_pkg(r, "app", "1.0.0", "alice", owners=["alice"], files=pkg_files("app","1.0.0",deps=["base-lib@^1.0.0"]), meta_over={"dependencies":["base-lib@^1.0.0"]})))
R(run("non-owner publishes", False, lambda r: write_pkg(r, "base-lib", "1.1.0", "alice"), contains="not an owner"))
R(run("replace existing version", False, lambda r: write_pkg(r, "base-lib", "1.0.0", "bob", files=pkg_files("base-lib","1.0.0",extra_files={"x.pnc":b"1"})), author="bob", contains="Published files can never"))
R(run("takeover via owners.json", False, lambda r: (write_pkg(r, "base-lib", "1.1.0", "alice"), json.dump({"owners":["alice"]}, open(os.path.join(r,"packages","base-lib","owners.json"),"w"))), contains="not an owner"))
R(run("new package claims other owner", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["bob"]), contains="exactly the PR author"))
R(run("typosquat / near-name", False, lambda r: write_pkg(r, "Base_Lib", "1.0.0", "alice", owners=["alice"]), contains="too close"))
R(run("touches other files", False, lambda r: (write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"]), open(os.path.join(r,"README.md"),"w").write("x")), contains="may only add files"))
R(run("modifies workflow", False, lambda r: (os.makedirs(os.path.join(r,".github","workflows")), open(os.path.join(r,".github","workflows","x.yml"),"w").write("x")), contains="may only add files"))
R(run("two packages at once", False, lambda r: (write_pkg(r,"a-lib","1.0.0","alice",owners=["alice"]), write_pkg(r,"b-lib","1.0.0","alice",owners=["alice"])), contains="exactly one package"))
R(run("sha mismatch", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], meta_over={"sha256":"0"*64}), contains="sha256"))
R(run("published_by lies", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], meta_over={"published_by":"bob"}), contains="published_by"))
R(run("path traversal in archive", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], files=pkg_files("my-lib","1.0.0",extra_files={"../evil.pnc":b"x"})), contains="unsafe path"))
R(run("absolute path in archive", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], files=pkg_files("my-lib","1.0.0",extra_files={"/etc/x":b"x"})), contains="unsafe path"))
def symtar(r):
    ti = tarfile.TarInfo("link"); ti.type = tarfile.SYMTYPE; ti.linkname = "/etc/passwd"
    write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], tar=make_tar(pkg_files("my-lib","1.0.0"), [ti]))
R(run("symlink in archive", False, symtar, contains="link or special"))
R(run("exe in archive", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], files=pkg_files("my-lib","1.0.0",extra_files={"run.exe":b"MZ"})), contains="not allowed"))
R(run("missing license", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], files=pkg_files("my-lib","1.0.0",lic="")), contains="license"))
R(run("version mismatch in package.json", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], files=pkg_files("my-lib","2.0.0")), contains="does not match"))
R(run("missing entry file", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], files=pkg_files("my-lib","1.0.0",entry="nope.pnc")), contains="Entry file"))
R(run("unknown dependency", False, lambda r: write_pkg(r, "app", "1.0.0", "alice", owners=["alice"], files=pkg_files("app","1.0.0",deps=["ghost@1.0.0"]), meta_over={"dependencies":["ghost@1.0.0"]}), contains="not in the registry"))
R(run("not a tarball", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], tar=b"hello"), contains="not a valid"))
R(run("bad version string", False, lambda r: write_pkg(r, "my-lib", "1.0", "alice", owners=["alice"]), contains="valid version"))
R(run("hostile author name", False, lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"]), author="al ice;rm", contains="not a valid GitHub"))
def nm(files): return lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], files=pkg_files("my-lib", "1.0.0", extra_files=files))
R(run("exe hidden by a trailing dot", False, nm({"run.exe.": b"MZ"}), contains="unsafe path"))
R(run("exe hidden by a trailing space", False, nm({"run.exe ": b"MZ"}), contains="unsafe path"))
R(run("hidden stream name", False, nm({"main.pnc:x.exe": b"MZ"}), contains="unsafe path"))
R(run("Windows device name", False, nm({"lib/NUL.pnc": b"x"}), contains="unsafe path"))
R(run("same file twice, other case", False, nm({"MAIN.pnc": b"x"}), contains="twice"))
R(run("second package.json behind ./", False, nm({"./package.json": b"{}"}), contains="twice"))
R(run(".package.json is an ordinary file", True, nm({".package.json": b"{}"})))
def over(**k): return lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"], meta_over=k)
R(run("terminal codes in the description", False, over(description="nice\x1b[2Jlib"), contains="one line of plain text"))
R(run("description is not text", False, over(description=["x"]), contains="one line of plain text"))
R(run("entry in the metadata lies", False, over(entry="../../x.pnc"), contains="entry does not match"))
R(run("odd dependency text", False, lambda r: write_pkg(r, "app", "1.0.0", "alice", owners=["alice"], files=pkg_files("app","1.0.0",deps=["base-lib@; rm"]), meta_over={"dependencies":["base-lib@; rm"]}), contains="every dependency"))

def review(label, want, setup, author, cfg=None):
    repo = tempfile.mkdtemp()
    try:
        git(repo, "init", "-q", "-b", "main"); git(repo, "config", "user.email", "t@t"); git(repo, "config", "user.name", "t")
        write_pkg(repo, "base-lib", "1.0.0", "bob", owners=["bob"])
        json.dump(cfg or {}, open(os.path.join(repo, "registry.json"), "w"))
        git(repo, "add", "-A"); git(repo, "commit", "-qm", "base"); git(repo, "checkout", "-qb", "pr"); setup(repo)
        git(repo, "add", "-A"); git(repo, "commit", "-qm", "pr")
        got = validate.needs_review(repo, "main", "pr", author); ok = got == want
        print(("PASS " if ok else "FAIL ") + label); return ok
    finally:
        shutil.rmtree(repo, ignore_errors=True)
new_lib = lambda r: write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"])
next_one = lambda r: write_pkg(r, "base-lib", "1.1.0", "bob")
R(review("new package waits for a person", True, new_lib, "alice"))
R(review("update by its owner does not wait", False, next_one, "bob"))
R(review("a maintainer's new package does not wait", False, new_lib, "alice", {"maintainers": ["Alice"]}))
R(review("review all", True, next_one, "bob", {"review": "all"}))
R(review("review none", False, new_lib, "alice", {"review": "none"}))
def special(mode):
    def setup(r):
        write_pkg(r, "my-lib", "1.0.0", "alice", owners=["alice"]); git(r, "add", "-A")
        git(r, "config", "core.symlinks", "false"); git(r, "config", "core.filemode", "false")
        blob = subprocess.run(["git", "-C", r, "rev-parse", ":packages/my-lib/owners.json"], capture_output=True, text=True).stdout.strip()
        git(r, "update-index", "--cacheinfo", "%s,%s,packages/my-lib/owners.json" % (mode, blob))
    return setup
R(run("a link instead of a file", False, special("120000"), contains="Only plain files"))
R(run("an executable file", False, special("100755"), contains="Only plain files"))
print("%d/%d passed" % (sum(results), len(results))); sys.exit(0 if all(results) else 1)
