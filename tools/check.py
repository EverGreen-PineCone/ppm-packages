#!/usr/bin/env python3
"""
The rules for a package. Everything the list says about one is read from its archive and from the GitHub
account that sent it, never from what the sender claims about it. The archive is only read, never unpacked or run.

  * a name belongs to the account that used it first (GitHub's number for the account: names can change hands)
  * a name can't be too close to another one: case and - _ . don't count
  * a version can never be replaced
  * the archive: size limits, no unsafe paths, links, programs or scripts, and a package.json with a name,
    version, license and an entry file that is there
  * every dependency is in the list already
"""
import hashlib, io, json, os, re, tarfile, zlib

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


def check(root, archive, login, user_id):
    """(problems, None) or ([], {"meta": ..., "owners": ...}). root: the list's folder."""
    errors = []
    err = errors.append
    if not USER_RE.match(login) or user_id <= 0:
        return ["'%s' is not a valid GitHub user name" % login], None
    if len(archive) > MAX_ARCHIVE_BYTES:
        return ["The archive is %d bytes; the limit is %d." % (len(archive), MAX_ARCHIVE_BYTES)], None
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
    except (tarfile.TarError, EOFError, OSError, ValueError, zlib.error) as e:
        return ["The archive is not a valid .tar.gz: %s" % e], None
    if errors:
        return errors, None
    if pkgjson is None:
        return ["The archive has no package.json at its top level."], None
    try:
        pj = json.loads(pkgjson)
    except Exception:
        return ["package.json inside the archive is not valid JSON."], None
    if not isinstance(pj, dict):
        return ["package.json must be an object."], None
    name, version = pj.get("name"), pj.get("version")
    if not isinstance(name, str) or not NAME_RE.match(name) or ".." in name or name.endswith(".") or RESERVED.match(name):
        return ["package.json: %r is not a valid package name (letters, digits, - _ . ; at most %d characters)." % (name, MAX_NAME)], None
    if not isinstance(version, str) or not VERSION_RE.match(version) or version.endswith("."):
        return ["package.json: %r is not a valid version (use 1.2.3)." % (version,)], None

    # ---- the name and who it belongs to
    home = os.path.join(root, "packages")
    existing = sorted(os.listdir(home)) if os.path.isdir(home) else []
    owners = [{"id": user_id, "name": login}]
    if name in existing:
        with open(os.path.join(home, name, "owners.json"), encoding="utf-8") as f:
            owners = json.load(f)["owners"]
        if user_id not in [o["id"] for o in owners]:
            return ["'%s' belongs to somebody else (%s). You are %s." % (name, ", ".join(o["name"] for o in owners), login)], None
        owners = [{"id": o["id"], "name": login if o["id"] == user_id else o["name"]} for o in owners]
        taken = {f.lower() for f in os.listdir(os.path.join(home, name))}
        if (version + ".json").lower() in taken or ("%s-%s.tar.gz" % (name, version)).lower() in taken:
            return ["%s@%s is already published. Versions can never be replaced - publish a new version number." % (name, version)], None
    for other in existing:
        if other != name and norm(other) == norm(name):
            err("The name '%s' is too close to the existing package '%s' (case and - _ . don't count)." % (name, other))

    # ---- what package.json says
    lic = pj.get("license")
    if not is_line(lic, 100) or not lic.strip():
        err("package.json needs a \"license\" (for example \"MIT\"). Everything in this list is public, so say "
            "what others may do with your code.")
    entry = pj.get("entry_point") or "main.pnc"
    if not isinstance(entry, str) or plain(entry) not in files:
        err("Entry file '%s' (package.json entry_point) is not in the archive." % entry)
    for key, most in (("description", 300), ("category", 60)):
        if not is_line(pj.get(key, ""), most):
            err("package.json: %s must be one line of plain text, at most %d characters." % (key, most))
    deps = pj.get("dependencies", [])
    if isinstance(deps, dict):
        deps = ["%s@%s" % (k, v) for k, v in deps.items()]
    if not isinstance(deps, list) or not all(isinstance(d, str) and DEP_RE.match(d) for d in deps):
        return errors + ["package.json: every dependency must look like \"name@^1.0.0\"."], None
    for d in deps:
        if d.split("@")[0] not in existing:
            err("Dependency '%s' is not in the list." % d.split("@")[0])
    if errors:
        return errors, None
    meta = {"name": name, "version": version, "description": pj.get("description", ""), "license": lic,
            "sha256": hashlib.sha256(archive).hexdigest(), "size": len(archive), "published_by": login,
            "dependencies": deps, "entry": entry}
    if pj.get("category"):
        meta["category"] = pj["category"]
    return [], {"meta": meta, "owners": owners}
