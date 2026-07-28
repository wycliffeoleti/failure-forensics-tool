#!/usr/bin/env bash
set -euo pipefail

case "${GITHUB_EVENT_NAME:-}" in
  pull_request)
    base_sha="${PULL_REQUEST_BASE:-}"
    ;;
  push)
    base_sha="${PUSH_BEFORE:-}"
    ;;
  *)
    echo "unsupported GitHub event: ${GITHUB_EVENT_NAME:-<unset>}" >&2
    exit 64
    ;;
esac

head_sha="${GITHUB_SHA:-}"
sha_pattern='^[0-9a-f]{40}$'

if [[ ! "$head_sha" =~ $sha_pattern ]]; then
  echo "GITHUB_SHA is not a full commit SHA" >&2
  exit 64
fi

git cat-file -e "${head_sha}^{commit}"

if [[ "$base_sha" == "0000000000000000000000000000000000000000" ]]; then
  base_sha="$(git hash-object -t tree /dev/null)"
elif [[ "$base_sha" =~ $sha_pattern ]]; then
  git cat-file -e "${base_sha}^{commit}"
else
  echo "event base is not a full commit SHA" >&2
  exit 64
fi

git diff --check "$base_sha" "$head_sha"
