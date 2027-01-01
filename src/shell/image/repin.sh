#!/usr/bin/env bash
# Move deploy/image/image.pin to an image that has ALREADY been published and read back (si#313's order:
# publish first, pin afterwards). Run by `release pin-pr` (the kernel's `release:pin-pr`, si#916) after
# `release push-image`, and by a person by hand the same way. It edits three lines and nothing else: the
# reference, the digest record the file keeps as the second source for that reference, and the kernel's own
# name for the same image, `simplon` in adapters/pins.py (si#848: a product's Python tests run in it).
#
#   src/shell/image/repin.sh <reference> <digest> [<pin file> <pins module>]
#   src/shell/image/repin.sh ghcr.io/marcozwyssig/simplon:v0.27.0 sha256:0123...
#
# Exit 0 when the file names <reference>: having changed it, or because it ALREADY named it and nothing
# was written. "Nothing to do" and "done" are still two answers, and since si#916 the TREE gives them:
# `release:pin-pr` opens a pull request only when the command changed a file. 2 on a usage error or a file
# it cannot read the way it expects.
set -euo pipefail

ref="${1:-}"
digest="${2:-}"
pin="${3:-$(dirname "$0")/../../../deploy/image/image.pin}"
pins="${4:-$(dirname "$0")/../../python/simplon/adapters/pins.py}"

case "$ref" in
    *:v[0-9]*) ;;
    *) echo "repin: '$ref' is not a reference pinned to a release tag (<image>:v<version>)" >&2; exit 2 ;;
esac
case "$digest" in
    sha256:[0-9a-f]*) ;;
    *) echo "repin: '$digest' is not a sha256 digest" >&2; exit 2 ;;
esac
[ -r "$pin" ] || { echo "repin: cannot read $pin" >&2; exit 2; }
[ "$(grep -c '^    "simplon": "[^"]*",$' "$pins")" = 1 ] || { echo "repin: $pins has no one line for the image \`simplon\`" >&2; exit 2; }

current="$(grep -v '^[[:space:]]*#' "$pin" | grep -v '^[[:space:]]*$' | head -n1 || true)"
moved="s|^    \"simplon\": \".*|    \"simplon\": \"$ref@$digest\",|"
if [ "$current" = "$ref" ]; then
    if ! grep -qF "    \"simplon\": \"$ref@" "$pins"; then
        tmp="$(mktemp)"
        sed "$moved" "$pins" > "$tmp"
        cat "$tmp" > "$pins"
        rm -f "$tmp"
        echo "repin: $pin already pins $ref; $pins now names it too"
        exit 0
    fi
    echo "repin: $pin already pins $ref; nothing written"
    exit 0
fi
[ -n "$current" ] || { echo "repin: $pin pins nothing yet, so there is no line to move" >&2; exit 2; }
grep -q '^#   v[^:]*: digest sha256:' "$pin" || {
    echo "repin: $pin has no '#   v<version>: digest sha256:...' record to append to" >&2; exit 2; }

tag="${ref##*:}"
tmp="$(mktemp)"
# The digest record goes after the last one and its continuation lines; the reference line is replaced
# where it stands.
awk -v cur="$current" -v ref="$ref" -v rec="#   ${tag}: digest ${digest}" '
    {
        lines[NR] = $0
        # A record may carry continuation lines, indented under it; the new record goes after those.
        if ($0 ~ /^#   v[^:]*: digest sha256:/) last = NR
        else if (last == NR - 1 && $0 ~ /^#     +[^ ]/) last = NR
    }
    END {
        for (i = 1; i <= NR; i++) {
            print (lines[i] == cur ? ref : lines[i])
            if (i == last) print rec
        }
    }' "$pin" > "$tmp"
cat "$tmp" > "$pin"
sed "$moved" "$pins" > "$tmp"
cat "$tmp" > "$pins"
rm -f "$tmp"
echo "repin: $pin now pins $ref ($digest)"
