#!/bin/sh
# Publish the version in backend/pyproject.toml: tag it and push the tag. GitHub then builds the image
# and stores it as ghcr.io/<owner>/honkura:<version>.
set -eu
cd "$(dirname "$0")/.."
version=$(sed -n 's/^version = "\(.*\)"/\1/p' backend/pyproject.toml | head -1)
[ -n "$version" ] || { echo "Could not read the version from backend/pyproject.toml"; exit 1; }
if [ -n "$(git status --porcelain)" ]; then echo "You have uncommitted changes. Commit them first."; exit 1; fi
git push
if git rev-parse "v$version" >/dev/null 2>&1; then echo "Tag v$version already exists. Raise the version first."; exit 1; fi
git tag "v$version"
git push origin "v$version"
echo "Pushed v$version. Watch the build:  gh run watch   (or the Actions tab on GitHub)"
