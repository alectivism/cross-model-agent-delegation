#!/usr/bin/env python3
"""UserPromptSubmit hook: tell Claude its context size once it is worth compacting.

Silent below the threshold. At or above it, prints one line, e.g.
  CONTEXT 312k (>=250k): compact at the next natural break (session-control skill)
Context = input + cache_read + cache_creation tokens of the last main-thread
assistant turn in the transcript. Threshold: CTX_HINT_K (default 250).
"""
import json, os, sys

K = float(os.environ.get("CTX_HINT_K", "250"))
try:
    path = json.load(sys.stdin).get("transcript_path") or ""
    with open(os.path.expanduser(path), "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400_000))
        lines = f.read().decode("utf-8", "ignore").splitlines()
except Exception:
    sys.exit(0)

for line in reversed(lines):
    if '"usage"' not in line or '"assistant"' not in line:
        continue
    try:
        rec = json.loads(line)
    except ValueError:
        continue
    if rec.get("isSidechain"):
        continue
    u = (rec.get("message") or {}).get("usage") or {}
    total = sum(u.get(k, 0) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    if total / 1000 >= K:
        print(f"CONTEXT {total/1000:.0f}k (>={K:.0f}k): compact at the next natural break (session-control skill)")
    break
