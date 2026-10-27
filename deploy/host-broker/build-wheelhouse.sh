#!/bin/bash
# Build the Host Broker wheelhouse for one CPU from PyPI and prove it matches
# the committed lock for that CPU byte for byte. The Runtime image carries the
# wheelhouse; the host-side venv installs from it offline.
#
# Usage: build-wheelhouse.sh <amd64|arm64> <dest> <requirements.txt> <lock-dir>
set -euo pipefail
test "$#" -eq 4 || { echo "usage: build-wheelhouse.sh <amd64|arm64> <dest> <requirements.txt> <lock-dir>" >&2; exit 2; }
arch="$1"; dest="$2"; requirements="$3"; lock="$4/wheelhouse-$1.sha256"
case "$arch" in
  amd64) platforms="--platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64" ;;
  arm64) platforms="--platform manylinux_2_28_aarch64 --platform manylinux_2_17_aarch64 --platform manylinux2014_aarch64" ;;
  *) echo "unsupported CPU architecture: $arch" >&2; exit 2 ;;
esac
test -f "$lock" || { echo "missing wheelhouse lock: $lock" >&2; exit 2; }
install -d "$dest"
# The SDK wheel is abi3 (one wheel for every CPython >= 3.7); PyYAML ships one
# wheel per interpreter, so the wheelhouse carries 3.9 through 3.13 and the
# host venv may use any of them. Binary wheels only: no source builds.
while IFS= read -r requirement; do
  requirement="${requirement%%#*}"
  requirement="$(printf '%s' "$requirement" | tr -d '[:space:]')"
  test -n "$requirement" || continue
  for python_version in 3.9 3.10 3.11 3.12 3.13; do
    # shellcheck disable=SC2086
    python -m pip download --disable-pip-version-check --quiet --no-deps --only-binary=:all: \
      --dest "$dest" --python-version "$python_version" --implementation cp $platforms "$requirement"
  done
done <"$requirements"
(cd "$dest" && sha256sum --check --strict --quiet "$lock")
# Every file in the wheelhouse must be in the lock; a wheel the lock does not
# name is not approved SDK bytes.
expected=$(grep -c '[^[:space:]]' "$lock")
actual=$(find "$dest" -mindepth 1 -maxdepth 1 -type f | wc -l)
test "$actual" -eq "$expected" || { echo "wheelhouse holds $actual files, the lock names $expected" >&2; exit 1; }
echo "wheelhouse for $arch verified: $expected files"
