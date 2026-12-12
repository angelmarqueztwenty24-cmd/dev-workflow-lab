#!/usr/bin/env bash
# commit-msg hook: make sure every commit carries a Trace-ID trailer.
# Existing trailers are kept. LAB_TRACE_ID pins a trace across many commits (one task, one id).
set -euo pipefail

msg_file="${1:?usage: stamp-trace-id.sh <commit-message-file>}"

if git interpret-trailers --parse "$msg_file" | grep -qi '^Trace-ID:'; then
  exit 0
fi

trace_id="${LAB_TRACE_ID:-trc_$(date -u +%Y%m%d)_$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')}"

if [[ ! "$trace_id" =~ ^trc_[a-z0-9_]{4,60}$ ]]; then
  echo "stamp-trace-id: LAB_TRACE_ID must match ^trc_[a-z0-9_]{4,60}\$ (got: $trace_id)" >&2
  exit 1
fi

git interpret-trailers --in-place --trailer "Trace-ID: $trace_id" "$msg_file"
