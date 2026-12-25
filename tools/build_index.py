#!/usr/bin/env python3
"""Rebuilds index.json (for ppm) and PACKAGES.md (for people) from packages/ (run by tools/publish.py, and by .github/workflows/build-index.yml after a change by hand).

index.json is generated, never edited by hand: every entry comes from the immutable
packages/<name>/<version>.json files, so the index can always be rebuilt from scratch.
"""
import json, os, re, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def semver_key(v):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-(.*))?$", v)
    pre = m.group(4)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 1 if pre is None else 0, pre or "")


def plain(text):
    """Text from a package, shown in PACKAGES.md as it is: it can't become a link, a picture or HTML."""
    return "".join(c if c.isalnum() or c in " ,-" else "&#%d;" % ord(c) for c in str(text))


def page(packages):
    out = ["# All packages", "",
           "There %s. In a terminal, `ppm search` shows the same list, `ppm search word` looks for something, and `ppm install name` gets one."
           % ("is 1 package" if len(packages) == 1 else "are %d packages" % len(packages)), "",
           "Nobody looks at packages before they appear here, so look inside one before you use it.", ""]
    groups = {}
    for name in packages:
        groups.setdefault(packages[name].get("category", "").strip().lower() or "other", []).append(name)
    for group in sorted(groups, key=lambda g: (g == "other", g)):
        out += ["## " + plain(group.capitalize()), "", "| Package | What it does | Newest | By | Licence |", "|---|---|---|---|---|"]
        for name in sorted(groups[group], key=str.lower):
            p = packages[name]
            out.append("| [%s](packages/%s) | %s | %s | %s | %s |" % (plain(name), name, plain(p["description"]), list(p["versions"])[-1],
                                                                     plain(", ".join(p["owners"])), plain(p["license"])))
        out.append("")
    return "\n".join(out)


def write(name, text):
    out = os.path.join(ROOT, name)
    old = open(out, encoding="utf-8").read() if os.path.exists(out) else ""
    if old != text:
        open(out, "w", encoding="utf-8", newline="\n").write(text)
    return old != text


def main():
    cfg = json.load(open(os.path.join(ROOT, "registry.json"), encoding="utf-8"))
    packages = {}
    pdir = os.path.join(ROOT, "packages")
    for name in sorted(os.listdir(pdir) if os.path.isdir(pdir) else []):
        d = os.path.join(pdir, name)
        if not os.path.isdir(d):
            continue
        try:
            owners = json.load(open(os.path.join(d, "owners.json"), encoding="utf-8"))["owners"]
        except Exception:
            continue
        versions = {}
        for fn in os.listdir(d):
            m = re.match(r"^(\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?)\.json$", fn)
            if not m:
                continue
            meta = json.load(open(os.path.join(d, fn), encoding="utf-8"))
            ver = m.group(1)
            if not os.path.exists(os.path.join(d, "%s-%s.tar.gz" % (name, ver))):
                continue
            versions[ver] = meta
        if not versions:
            continue
        ordered = sorted(versions, key=semver_key)
        newest = versions[ordered[-1]]
        entry = {
            "description": newest.get("description", ""),
            "license": newest.get("license", ""),
            "owners": [o["name"] for o in owners],
            "owner_ids": [o["id"] for o in owners],
            "versions": {},
        }
        if newest.get("category"):
            entry["category"] = newest["category"]
        for v in ordered:
            m = versions[v]
            entry["versions"][v] = {
                "url": "packages/%s/%s-%s.tar.gz" % (name, name, v),
                "sha256": m["sha256"],
                "dependencies": m.get("dependencies", []),
                "entry": m.get("entry", "main.pnc"),
            }
        packages[name] = entry
    index = {
        "registry": {"name": cfg.get("name", "PineCone packages"), "repo": cfg.get("repo", "")},
        "auth": {"github_client_id": cfg.get("github_client_id", ""), "repo": cfg.get("repo", ""),
                 "branch": cfg.get("branch", "main")},
        "packages": packages,
    }
    for tool in ("ppm", "pinecone"):           # the newest versions: what "a newer one is available" is based on
        if cfg.get(tool):
            index[tool] = cfg[tool]
    text = json.dumps(index, indent=2, sort_keys=True) + "\n"
    write("PACKAGES.md", page(packages))
    if write("index.json", text):
        print("index.json updated (%d packages)" % len(packages))
    else:
        print("index.json already up to date (%d packages)" % len(packages))


if __name__ == "__main__":
    sys.exit(main())
