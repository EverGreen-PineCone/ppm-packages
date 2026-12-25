#!/bin/bash
# Rebuilds index.json and PACKAGES.md from the newest main and pushes it. If somebody else pushed meanwhile, starts again from theirs.
set -e
git config user.name "ppm-packages"
git config user.email "ppm-packages@users.noreply.github.com"
for try in 1 2 3 4 5 6; do
    git fetch -q origin main
    git checkout -q -B main origin/main
    python3 -I tools/build_index.py
    git add index.json PACKAGES.md
    if git diff --cached --quiet; then exit 0; fi
    git commit -q -m "Update index.json"
    if git push -q origin main; then exit 0; fi
    sleep $((try * 2))
done
echo "index.json could not be pushed" >&2
exit 1
