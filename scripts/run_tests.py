#!/usr/bin/env python3
"""Run every tests/ folder in the repo, several at once. Prints each folder's summary line and the output of any that fail."""
import concurrent.futures
import glob
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
folders = sorted({os.path.dirname(p) for p in glob.glob(os.path.join(ROOT, "**/tests/test_*.py"), recursive=True)})


def one(folder):
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", folder], cwd=ROOT, capture_output=True, text=True)
    return folder, r.returncode, r.stdout + r.stderr


failed = 0
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    for folder, code, out in pool.map(one, folders):
        lines = out.strip().splitlines()
        ran = next((x for x in lines if x.startswith("Ran ")), "no summary")
        bad = code != 0 or ran.startswith("Ran 0 ")
        failed += bad
        print(f"{'FAIL' if bad else 'ok  '} {os.path.relpath(folder, ROOT)}: {ran}, {lines[-1] if lines else ''}")
        if bad:
            print(out)
sys.exit(1 if failed or not folders else 0)
