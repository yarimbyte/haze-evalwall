#!/bin/sh
# Prints the CHANGELOG.md section of the version in VERSION, and fails when there is none.
version=$(cat VERSION) || exit 1
notes=$(awk -v h="## $version" '$0 == h { on = 1; next } /^## / { on = 0 } on' CHANGELOG.md)
[ -n "$(printf %s "$notes" | tr -d '[:space:]')" ] || { echo "CHANGELOG.md has no notes under \"## $version\"." >&2; exit 1; }
printf '%s\n' "$notes" | sed '1{/^$/d;}'
