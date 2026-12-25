#!/usr/bin/env bash
# Build only committed sources. This command never starts or replaces a container.
set -euo pipefail
cd "$(dirname "$0")/.."
revision=$(git rev-parse --verify HEAD)
image="${HORIZON_IMAGE:-horizon-horizon}:$revision"
git archive --format=tar "$revision" | docker build --build-arg "HORIZON_GIT_SHA=$revision" --tag "$image" -
label=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")
if [[ "$label" != "$revision" ]]; then
    echo 'Image revision does not match the source commit' >&2
    exit 1
fi
id=$(docker image inspect --format '{{.Id}}' "$image")
digests=$(docker image inspect --format '{{json .RepoDigests}}' "$image")
record_dir=$(git rev-parse --git-path horizon-builds)
mkdir -p "$record_dir"
printf '%s\t%s\t%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$revision" "$image" "$id" "$digests" | tee -a "$record_dir/images.tsv"
