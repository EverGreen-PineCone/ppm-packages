#!/usr/bin/env python3
"""
Validates a package-publish pull request for the PineCone registry.

Run by .github/workflows/check-pr.yml from a checkout of the BASE branch (trusted code).
The pull request's files are only ever READ, as data, with `git show` - nothing in them is executed.

    python tools/validate.py --base <sha> --head <sha> --author <github-login> [--repo <dir>]

Exit code 0 = the PR is a valid publish and may be merged. Exit code 1 = problems (printed, one per line).

Rules (all enforced here, on the server side, not just in the ppm client):
  * a PR touches files only under packages/<name>/ and adds exactly one new version of one package
  * nothing already published is ever modified, replaced or deleted (versions are immutable)
  * a new package must list the PR author as its only owner; an existing package may only be
    published to by one of its owners
  * a package name may not collide with an existing one once '-', '_' and '.' and case are ignored
  * the archive: size limits, no absolute / '..' paths, no links or device files, no executables,
    contains a package.json whose name/version/license match, and its entry file
  * metadata sha256/size match the archive; every dependency already exists in the registry
A valid publish is merged at once, except a new package: that waits for a maintainer (see needs_review).
"""
import argparse, hashlib, io, json, re, subprocess, sys, tarfile

MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
MAX_UNPACKED_BYTES = 50 * 1024 * 1024
MAX_FILES = 2000
MAX_NAME = 100
BANNED_EXT = {".exe", ".dll", ".bat", ".cmd", ".com", ".scr", ".msi", ".ps1", ".psm1", ".vbs", ".js", ".jar",
              ".sh", ".so", ".dylib", ".app", ".apk", ".lnk", ".reg", ".sys", ".cpl", ".pif", ".hta"}
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
VERSION_RE = re.compile(r"^\d{1,9}\.\d{1,9}\.\d{1,9}(-[A-Za-z0-9.-]{1,30})?$")
DEP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}(@[\^~]?\d{1,9}(\.\d{1,9}){0,2}(-[A-Za-z0-9.-]{1,30})?)?$")
# device names that Windows treats specially, in any folder and with any ending
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.I)
USER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def plain(n):
    """An archive path without a leading ./ (and nothing else taken off: ".package.json" is not "package.json")."""
    while n.startswith("./"):
        n = n[2:]
    return n


def unsafe_path(n):
    parts = plain(n).split("/")
    return (n.startswith("/") or "\\" in n or not all(parts) or
            any(p in (".", "..") or p != p.rstrip(" .") or RESERVED.match(p) for p in parts) or
            any(ord(c) < 32 or c in '<>:"|?*' for c in n))


def is_line(v, most):
    """Text that is safe to print in somebody's terminal: one short line, no control characters."""
    return isinstance(v, str) and len(v) <= most and v.isprintable()


def norm(name):
    return re.sub(r"[-_.]+", "-", name.lower())


class Git:
    def __init__(self, repo):
        self.repo = repo

    def run(self, *args, binary=False):
        p = subprocess.run(["git", "-C", self.repo] + list(args), capture_output=True)
        if p.returncode != 0:
            raise RuntimeError("git %s failed: %s" % (" ".join(args), p.stderr.decode("utf-8", "replace").strip()))
        return p.stdout if binary else p.stdout.decode("utf-8", "replace")

    def show(self, rev, path):
        return self.run("show", "%s:%s" % (rev, path), binary=True)

    def exists(self, rev, path):
        p = subprocess.run(["git", "-C", self.repo, "cat-file", "-e", "%s:%s" % (rev, path)], capture_output=True)
        return p.returncode == 0

    def ls_dirs(self, rev, path):
        out = self.run("ls-tree", "--name-only", "-d", rev, path.rstrip("/") + "/")
        return [l.split("/")[-1] for l in out.splitlines() if l.strip()]

    def ls_files(self, rev, path):
        out = self.run("ls-tree", "--name-only", rev, path.rstrip("/") + "/")
        return [l.split("/")[-1] for l in out.splitlines() if l.strip()]


def validate(repo, base, head, author):
    errors = []
    err = errors.append
    git = Git(repo)
    author_l = author.lower()
    if not USER_RE.match(author):
        return ["PR author '%s' is not a valid GitHub user name" % author]

    # ---- 1. what changed?
    raw = git.run("diff", "--no-renames", "--name-status", "-z", "%s...%s" % (base, head))
    parts = raw.split("\0")
    changes = []
    for i in range(0, len(parts) - 1, 2):
        if parts[i]:
            changes.append((parts[i][0], parts[i + 1]))
    if not changes:
        return ["The pull request changes nothing."]
    # plain files only: git can also hold links, which would point somewhere else once they are copied to main
    for line in git.run("diff", "--no-renames", "--raw", "-z", "%s...%s" % (base, head)).split("\0"):
        if line.startswith(":") and line.split()[1] not in ("100644", "000000"):
            return ["Only plain files can be published (no links, no executable files)."]

    names = set()
    for status, path in changes:
        m = re.match(r"^packages/([^/]+)/([^/]+)$", path)
        if not m:
            err("Not allowed to change '%s': a publish may only add files under packages/<name>/." % path)
            continue
        names.add(m.group(1))
        if status != "A" and not (status == "M" and m.group(2) == "owners.json"):
            err("'%s' already exists or is being removed. Published files can never be changed or deleted "
                "(status %s)." % (path, status))
    if errors:
        return errors
    if len(names) != 1:
        return ["A publish must touch exactly one package (found: %s)." % ", ".join(sorted(names))]
    name = names.pop()
    if not NAME_RE.match(name) or ".." in name:
        return ["'%s' is not a valid package name (letters, digits, - _ . ; at most %d characters)." % (name, MAX_NAME)]

    # ---- 2. name collisions
    existing = git.ls_dirs(base, "packages")
    is_new = name not in existing
    if is_new:
        for other in existing:
            if norm(other) == norm(name):
                err("The name '%s' is too close to the existing package '%s' (names are compared ignoring "
                    "case and - _ .)." % (name, other))
    # ---- 3. ownership
    owners_path = "packages/%s/owners.json" % name
    changed_paths = {p for _, p in changes}
    if is_new:
        if owners_path not in changed_paths:
            err("A new package must add %s listing you as the owner." % owners_path)
        else:
            try:
                owners = json.loads(git.show(head, owners_path))["owners"]
                if [o.lower() for o in owners] != [author_l]:
                    err("A new package's owners.json must list exactly the PR author (%s)." % author)
            except Exception:
                err("%s is not valid JSON of the form {\"owners\": [\"you\"]}." % owners_path)
    else:
        try:
            base_owners = [o.lower() for o in json.loads(git.show(base, owners_path))["owners"]]
        except Exception:
            base_owners = []
            err("Existing package '%s' has no readable owners.json - needs a registry maintainer." % name)
        if author_l not in base_owners:
            err("You (%s) are not an owner of '%s'. Owners: %s." % (author, name, ", ".join(base_owners) or "none"))
        if owners_path in changed_paths:
            try:
                new_owners = json.loads(git.show(head, owners_path))["owners"]
                if not (isinstance(new_owners, list) and new_owners and all(isinstance(o, str) and USER_RE.match(o) for o in new_owners)):
                    err("owners.json must be {\"owners\": [github user names]}.")
                elif author_l not in [o.lower() for o in new_owners]:
                    err("You cannot remove yourself from the owners in the same change.")
                elif len(changed_paths) > 1:
                    err("Changing owners must be a separate pull request from publishing a version.")
            except Exception:
                err("%s is not valid JSON." % owners_path)
            if len(changed_paths) == 1 and not errors:
                return errors          # a pure owners change by an owner is fine
    if errors:
        return errors

    # ---- 4. exactly one new version: <ver>.json + <name>-<ver>.tar.gz
    versions = set()
    for p in changed_paths:
        fn = p.split("/")[-1]
        if fn == "owners.json":
            continue
        m = re.match(r"^(%s)-(.+)\.tar\.gz$" % re.escape(name), fn)
        m2 = re.match(r"^(.+)\.json$", fn)
        if m:
            versions.add(m.group(2))
        elif m2:
            versions.add(m2.group(1))
        else:
            err("Unexpected file '%s'. Expected %s-<version>.tar.gz and <version>.json." % (p, name))
    if len(versions) != 1:
        err("A publish must add exactly one version (found: %s)." % (", ".join(sorted(versions)) or "none"))
    if errors:
        return errors
    version = versions.pop()
    if not VERSION_RE.match(version):
        return ["'%s' is not a valid version (use 1.2.3)." % version]
    arch_path = "packages/%s/%s-%s.tar.gz" % (name, name, version)
    meta_path = "packages/%s/%s.json" % (name, version)
    for need in (arch_path, meta_path):
        if need not in changed_paths:
            err("Missing %s." % need)
    if errors:
        return errors
    if not is_new and (git.exists(base, arch_path) or git.exists(base, meta_path)):
        return ["%s@%s is already published. Versions can never be replaced - publish a new version number." % (name, version)]

    # ---- 5. the archive (read as data, never extracted to disk)
    archive = git.show(head, arch_path)
    if len(archive) > MAX_ARCHIVE_BYTES:
        return ["Archive is %d bytes; the limit is %d." % (len(archive), MAX_ARCHIVE_BYTES)]
    pkgjson, files, seen = None, [], set()
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tf:
            total = 0
            for member in tf:
                n = member.name
                if member.isdir():
                    continue
                if not member.isreg():
                    err("Archive entry '%s' is a link or special file - not allowed." % n)
                    continue
                if unsafe_path(n):
                    err("Archive entry %r has an unsafe path." % n)
                    continue
                if plain(n).lower() in seen:
                    err("Archive entry '%s' is in the archive twice." % n)
                    continue
                seen.add(plain(n).lower())
                if len(n) > 200:
                    err("Archive entry name too long: '%s...'." % n[:40])
                    continue
                ext = ("." + n.rsplit(".", 1)[-1].lower()) if "." in n.split("/")[-1] else ""
                if ext in BANNED_EXT:
                    err("Archive entry '%s': executable/script file types (%s) are not allowed." % (n, ext))
                    continue
                total += member.size
                files.append(plain(n))
                if total > MAX_UNPACKED_BYTES or len(files) > MAX_FILES:
                    err("Archive unpacks to too much (limit %d MB / %d files)." % (MAX_UNPACKED_BYTES >> 20, MAX_FILES))
                    break
                if plain(n) == "package.json":
                    pkgjson = tf.extractfile(member).read(1 << 20)
    except (tarfile.TarError, EOFError, OSError) as e:
        return ["The archive is not a valid .tar.gz: %s" % e]
    if errors:
        return errors
    if pkgjson is None:
        return ["The archive has no package.json at its top level."]
    try:
        pj = json.loads(pkgjson)
    except Exception:
        return ["package.json inside the archive is not valid JSON."]
    if not isinstance(pj, dict):
        return ["package.json must be an object."]
    if pj.get("name") != name:
        err("package.json name '%s' does not match the package '%s'." % (pj.get("name"), name))
    if pj.get("version") != version:
        err("package.json version '%s' does not match '%s'." % (pj.get("version"), version))
    lic = pj.get("license")
    if not isinstance(lic, str) or not lic.strip() or len(lic) > 100:
        err("package.json needs a \"license\" (for example \"MIT\"). Everything in this registry is public, so say "
            "what others may do with your code.")
    entry = pj.get("entry_point") or "main.pnc"
    if not isinstance(entry, str) or plain(entry) not in files:
        err("Entry file '%s' (package.json entry_point) is not in the archive." % entry)

    # ---- 6. metadata file matches the archive
    try:
        meta = json.loads(git.show(head, meta_path))
    except Exception:
        return errors + ["%s is not valid JSON." % meta_path]
    sha = hashlib.sha256(archive).hexdigest()
    if meta.get("sha256") != sha:
        err("%s: sha256 does not match the archive (expected %s)." % (meta_path, sha))
    if meta.get("name") != name or meta.get("version") != version:
        err("%s: name/version do not match." % meta_path)
    if str(meta.get("published_by", "")).lower() != author_l:
        err("%s: published_by must be the PR author (%s)." % (meta_path, author))
    for key, most in (("description", 300), ("category", 60)):
        if not is_line(meta.get(key, ""), most):
            err("%s: %s must be one line of plain text, at most %d characters." % (meta_path, key, most))
    if meta.get("entry", "main.pnc") != entry:
        err("%s: entry does not match package.json." % meta_path)
    if meta.get("license") != lic:
        err("%s: license does not match package.json." % meta_path)
    if meta.get("size") != len(archive):
        err("%s: size does not match the archive (%d bytes)." % (meta_path, len(archive)))
    deps = pj.get("dependencies", [])
    if isinstance(deps, dict):
        deps = ["%s@%s" % (k, v) for k, v in deps.items()]
    if not isinstance(deps, list) or not all(isinstance(d, str) and DEP_RE.match(d) for d in deps):
        return errors + ["package.json: every dependency must look like \"name@^1.0.0\"."]
    if meta.get("dependencies", []) != deps:
        err("%s: dependencies do not match package.json." % meta_path)
    for d in deps:
        dn = str(d).split("@")[0]
        if dn not in existing and dn != name:
            err("Dependency '%s' is not in the registry." % dn)
    return errors


def needs_review(repo, base, head, author):
    """registry.json on the base branch says whose publishes wait for a maintainer:
    "review": "new" (first version of a package, the default), "all" or "none"."""
    git = Git(repo)
    try:
        cfg = json.loads(git.show(base, "registry.json"))
    except Exception:
        cfg = {}
    rule = cfg.get("review", "new")
    if rule == "none" or author.lower() in [str(m).lower() for m in cfg.get("maintainers", [])]:
        return False
    if rule == "all":
        return True
    changed = [p for p in git.run("diff", "--no-renames", "--name-only", "-z", "%s...%s" % (base, head)).split("\0") if p]
    return changed[0].split("/")[1] not in git.ls_dirs(base, "packages")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--author", required=True)
    a = ap.parse_args()
    try:
        errs = validate(a.repo, a.base, a.head, a.author)
        review = not errs and needs_review(a.repo, a.base, a.head, a.author)
    except Exception as e:           # never merge on an unexpected failure
        errs = ["Internal validator error: %s" % e]
    if errs:
        print("PUBLISH REJECTED:")
        for e in errs:
            print(" - " + e)
        sys.exit(1)
    if review:
        print("WAITING FOR REVIEW: every automatic check passed. This is a new package, so a person looks at it "
              "before it goes public. Nothing more to do: it appears once it is accepted.")
    print("OK: publish is valid.")
    print("VERDICT: " + ("review" if review else "merge"))


if __name__ == "__main__":
    main()
