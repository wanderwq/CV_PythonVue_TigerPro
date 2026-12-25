#!/usr/bin/env bash
# Build only the isolated service from the pinned private checkout.
set -euo pipefail
umask 077
repo=${1:?local private repository}
out=${2:?output binary outside both worktrees}
[[ "$out" = /* && ! -e "$out" ]]
rev=$(cat "$(dirname "$0")/revision")
[[ "$rev" =~ ^[0-9a-f]{40}$ ]]
src=$(mktemp -d)
trap 'rm -rf -- "$src"' EXIT
git -C "$repo" archive "$rev" vision-license | tar -xf - -C "$src"
cd "$src/vision-license"
# The legacy embed directive requires an entry. The isolated binary serves no web UI.
mkdir -p web/dist
printf 'disabled\n' > web/dist/index.html
CGO_ENABLED=0 go build -mod=readonly -trimpath -tags tigerpreview -ldflags='-s -w' -o "$out" .
