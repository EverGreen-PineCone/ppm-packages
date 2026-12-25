#!/bin/bash
# Adds the files of a checked pull request to main, together with the new index, as one commit.
#   tools/publish.sh <commit that was checked> <GitHub name> <GitHub user number>
# Not GitHub's own Merge button: that writes the publisher's private email address into the public history.
# The files are only ever copied, never run. If somebody else was published meanwhile, it checks again and starts from there.
set -e
HEAD_SHA="$1"; LOGIN="$2"; USER_ID="$3"
git config user.name "ppm-packages"
git config user.email "ppm-packages@users.noreply.github.com"
for try in 1 2 3 4 5 6; do
    git fetch -q origin main
    git checkout -q -f -B main origin/main
    python3 -I tools/validate.py --base HEAD --head "$HEAD_SHA" --author "$LOGIN"
    git diff --no-renames --name-only -z "HEAD...$HEAD_SHA" | while IFS= read -r -d '' file; do git checkout -q "$HEAD_SHA" -- "$file"; done
    title="$(git diff --cached --name-only | sed -nE 's#^packages/([^/]+)/([0-9][^/]*)\.json$#Publish \1 \2#p' | head -1)"
    python3 -I tools/build_index.py
    git add index.json PACKAGES.md
    git commit -q --author="$LOGIN <$USER_ID+$LOGIN@users.noreply.github.com>" -m "$title"
    if git push -q origin main; then exit 0; fi
    sleep $((try * 2))
done
echo "The package could not be added" >&2
exit 1
