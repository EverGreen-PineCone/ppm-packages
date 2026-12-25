#!/usr/bin/env python3
"""
Puts one package into the list. Run by .github/workflows/publish.yml for an issue that `ppm publish` opened:

    BODY=<the issue's text> LOGIN=<who opened it> USER_ID=<GitHub's number for them> python3 -I tools/publish.py

The issue names a gist of the sender that holds the archive as base64, in parts:
    gist: <its id>      parts: <how many>      sha256: <of the archive>
The archive is fetched once, and exactly those bytes are checked and stored. Nothing in it is ever run.
Prints PUBLISHED or PUBLISH REJECTED with the reasons: that becomes the answer in the issue.
"""
import base64, hashlib, json, os, re, subprocess, sys, time, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_index, check                                                                    # noqa: E402

GISTS = os.environ.get("PPM_GISTS", "https://gist.githubusercontent.com")
MOST = check.MAX_ARCHIVE_BYTES * 4 // 3 + 1000
BOT = ["-c", "user.name=ppm-packages", "-c", "user.email=ppm-packages@users.noreply.github.com"]


def git(*args, ok=(0,)):
    p = subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True)
    if p.returncode not in ok:
        raise RuntimeError("git %s: %s" % (args[0], p.stderr.strip()))
    return p.returncode


def rejected(reasons):
    """Indented, so that GitHub shows it as it is: a file name in it can't become a link or call somebody."""
    print("PUBLISH REJECTED:\n")
    for r in reasons:
        print("    - " + "".join(c if c.isprintable() else "?" for c in r)[:500])
    return 0


def fetch(body, login):
    def field(name, pattern):
        m = re.search(r"^%s: (%s)\r?$" % (name, pattern), body, re.M)
        return m.group(1) if m else None
    gist, parts, sha = field("gist", "[0-9a-f]{20,40}"), field("parts", "[1-9]"), field("sha256", "[0-9a-f]{64}")
    if not (gist and parts and sha):
        return None, "This issue holds no package. `ppm publish` writes these issues itself: run it in the folder of your package."
    text = b""
    for i in range(1, int(parts) + 1):
        for again in range(4):
            try:
                with urllib.request.urlopen("%s/%s/%s/raw/part%d.txt" % (GISTS, login, gist, i), timeout=60) as r:
                    part = r.read(MOST - len(text) + 1)
                break
            except OSError as e:
                print("part %d: %s" % (i, e), file=sys.stderr)
                time.sleep(2 * (again + 1))
        else:
            return None, "The package could not be fetched. Publish it again."
        text += part
        if len(text) > MOST:
            return None, "The archive is too large; the limit is %d MB." % (check.MAX_ARCHIVE_BYTES >> 20)
    try:
        archive = base64.b64decode(text, validate=True)
    except ValueError:
        archive = b""
    if hashlib.sha256(archive).hexdigest() != sha:
        return None, "The package arrived damaged. Publish it again."
    return archive, None


def store(archive, found, login, user_id):
    meta = found["meta"]
    home = os.path.join(ROOT, "packages", meta["name"])
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, "%s-%s.tar.gz" % (meta["name"], meta["version"])), "wb") as f:
        f.write(archive)
    for name, value in ((meta["version"] + ".json", meta), ("owners.json", {"owners": found["owners"]})):
        with open(os.path.join(home, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(value, indent=2) + "\n")
    sys.stdout, out = sys.stderr, sys.stdout
    build_index.main()
    sys.stdout = out
    git("add", "-A", "-f", "packages/" + meta["name"], "index.json", "PACKAGES.md")
    # the address GitHub gives everyone instead of their private one: this history is public
    git(*BOT, "commit", "-q", "--author=%s <%d+%s@users.noreply.github.com>" % (login, user_id, login),
        "-m", "Publish %s %s" % (meta["name"], meta["version"]))


def main():
    login, user_id = os.environ["LOGIN"], int(os.environ["USER_ID"])
    if not check.USER_RE.match(login):
        return rejected(["'%s' is not a valid GitHub user name" % login])
    archive, problem = fetch(os.environ["BODY"], login)
    if problem:
        return rejected([problem])
    for again in range(6):              # somebody else may be published at the same moment: then start again from there
        git("fetch", "-q", "origin", "main")
        git("checkout", "-q", "-f", "-B", "main", "origin/main")
        problems, found = check.check(ROOT, archive, login, user_id)
        if problems:
            return rejected(problems)
        store(archive, found, login, user_id)
        if git("push", "-q", "origin", "main", ok=(0, 1)) == 0:
            print("PUBLISHED: %s %s. It can be installed within a few minutes." % (found["meta"]["name"], found["meta"]["version"]))
            return 0
        time.sleep(2 * (again + 1))
    raise RuntimeError("could not push")


if __name__ == "__main__":
    sys.exit(main())
