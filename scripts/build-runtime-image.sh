#!/bin/bash
# Build the Paper Runtime image on this machine and print its identity.
#
# The image identity the host control plane uses is the image ID
# (sha256:<64 hex>, a content hash Docker assigns locally); no registry is
# involved. Usage:
#   scripts/build-runtime-image.sh [--platform linux/amd64|linux/arm64] [--tag NAME]
# Prints one JSON line with image_id, tag, platform, source_sha and built_at.
set -euo pipefail
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
machine=$(uname -m)
case "$machine" in
  x86_64) platform="linux/amd64" ;;
  aarch64|arm64) platform="linux/arm64" ;;
  *) platform="" ;;
esac
tag="aiql-runtime:local"
allow_dirty=false
while test "$#" -gt 0; do
  case "$1" in
    --platform) platform="$2"; shift 2 ;;
    --tag) tag="$2"; shift 2 ;;
    --allow-dirty) allow_dirty=true; shift ;;
    *) echo "usage: $0 [--platform linux/amd64|linux/arm64] [--tag NAME] [--allow-dirty]" >&2; exit 2 ;;
  esac
done
case "$platform" in
  linux/amd64|linux/arm64) ;;
  *) echo "unsupported platform '$platform' (machine $machine); pass --platform linux/amd64 or linux/arm64" >&2; exit 2 ;;
esac
# The build context is the working tree, so source_sha describes the image
# only when the tree is exactly HEAD. A dirty tree is refused unless asked for,
# and is then reported as such so nothing binds the SHA to those bytes.
source_sha=$(git -C "$repo" rev-parse HEAD)
source_dirty=false
if test -n "$(git -C "$repo" status --porcelain --untracked-files=all)"; then
  source_dirty=true
  if test "$allow_dirty" != true; then
    echo "the working tree differs from HEAD $source_sha; commit first or pass --allow-dirty (the image is then not bound to a SHA)" >&2
    exit 1
  fi
fi
docker buildx build --load --platform "$platform" --target runtime --tag "$tag" \
  --file "$repo/deploy/container/Dockerfile" "$repo" >&2
image_id=$(docker image inspect --format '{{.Id}}' "$tag")
case "$image_id" in
  sha256:????????????????????????????????????????????????????????????????) ;;
  *) echo "unexpected image id: $image_id" >&2; exit 1 ;;
esac
printf '{"schema_version":1,"image_id":"%s","tag":"%s","platform":"%s","source_sha":"%s","source_dirty":%s,"built_at":"%s"}\n' \
  "$image_id" "$tag" "$platform" "$source_sha" "$source_dirty" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
