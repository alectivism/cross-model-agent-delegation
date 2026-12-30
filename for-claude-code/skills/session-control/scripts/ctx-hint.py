#!/usr/bin/env python3
"""UserPromptSubmit hook: tell Claude its context size once it is worth compacting.

Silent below the threshold. At or above it, prints one line, e.g.
  CONTEXT 312k (>=250k): compact at the next natural break (session-control skill)
The size is that of the last main-thread turn in the transcript, or what a
compaction left. Threshold: CTX_HINT_K (default 250).
"""
import json
import os
import sys

if sys.argv[1:]:
    print(__doc__)
    sys.exit(0)
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
try:
    from session_ctl import context_k
    least = float(os.environ.get("CTX_HINT_K") or 250)
    size = context_k(os.path.expanduser(json.load(sys.stdin).get("transcript_path") or ""))
except Exception:  # a hint must never get in the way of a prompt
    sys.exit(0)
if size and size >= least:
    print(f"CONTEXT {size:.0f}k (>={least:.0f}k): compact at the next natural break (session-control skill)")
