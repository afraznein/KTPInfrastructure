#!/usr/bin/env bash
# Copy one directory out of a built image into the artifacts tree, or fail.
#
# Usage: extract-artifact.sh <container-name> <image> <path-in-image> <dest-dir>
#
# A leftover container from an interrupted run is removed first: with it in
# place, `docker create` fails on the name and `docker cp` would copy from the
# OLD container. Any failed create or copy exits non-zero, so make stops before
# a SOURCE_SHA stamp can describe artifacts that were never extracted.
set -euo pipefail

if [ "$#" -ne 4 ]; then
    echo "usage: $0 <container-name> <image> <path-in-image> <dest-dir>" >&2
    exit 2
fi
name=$1 image=$2 src=$3 dest=$4

docker rm -f "$name" >/dev/null 2>&1 || true
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT

if ! docker create --name "$name" "$image" >/dev/null; then
    echo "ERROR: could not create a container from $image; nothing extracted" >&2
    exit 1
fi
mkdir -p "$dest"
if ! docker cp "$name:$src" "$dest/"; then
    echo "ERROR: could not copy $src out of $image into $dest" >&2
    exit 1
fi
echo "  extracted $image:$src -> $dest"
