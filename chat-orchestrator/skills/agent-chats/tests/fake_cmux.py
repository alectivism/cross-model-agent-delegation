"""Stands in for `cmux` and `ps` in the tests: answers from $FAKE/world.json and notes every call in $FAKE/calls.jsonl."""
import json
import os
import re
import sys

ROOT = os.environ["FAKE"]
with open(f"{ROOT}/world.json") as f:
    world = json.load(f)
args = [a for a in sys.argv[1:] if a not in ("--json", "--id-format", "both")]


def save():
    with open(f"{ROOT}/world.json", "w") as f:
        json.dump(world, f)


def option(name):
    return args[args.index(name) + 1] if name in args else ""


def tab(key):
    found = next((t for t in world["tabs"] if key in (t["id"], t["ref"])), None)
    if not found:
        sys.exit("Error: surface not found")
    return found


def answer(value):
    print(json.dumps(value))


if os.path.basename(sys.argv[0]) == "ps":
    if "-t" in args:
        print("\n".join(world["ps"].get(option("-t"), [])))
    else:
        print("\n".join(world.get("below", [])))
    sys.exit()

with open(f"{ROOT}/calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\n")
if world.get("busy"):
    sys.exit("Error: Command timed out")
if args[0] == "tree":
    spaces = {}
    for t in world["tabs"]:
        spaces.setdefault((t.get("window", "W"), t["ws"]), []).append({**t, "type": "terminal"})
    answer({"windows": [{"workspaces": [{"id": ws, "panes": [{"surfaces": s}]} for (win, ws), s in spaces.items() if win == w]} for w in sorted({w for w, _ in spaces})]})
elif args[0] == "sessions":
    answer({"sessions": [s for s in world["sessions"] if option("--surface") in ("", s["surface_id"])]})
elif args[0] == "rpc":
    given = json.loads(args[2])
    if args[1] == "surface.list":
        ws = given["workspace_id"]
        answer({"surfaces": [{"id": t["id"], "ref": t["ref"], "type": "terminal", "requested_working_directory": t.get("cwd")} for t in world["tabs"] if ws in (t["ws"], t.get("ws_ref"))]})
    elif args[1] == "surface.input_state":
        answer({"agent": True, "state": "empty", "waiting_on_human": False, **world["box"].get(given["surface_id"], {})})
elif args[0] == "read-screen":
    t = tab(option("--surface"))
    shown = world["screens"].get(t["id"], "")
    if isinstance(shown, list):
        shown = shown.pop(0) if len(shown) > 1 else shown[0]
        save()
    print(shown)
elif args[0] in ("new-surface", "new-workspace"):
    n = len(world["tabs"]) + 1
    new = {"id": f"BBBBBBBB-0000-4000-8000-{n:012d}", "ref": f"surface:{n}", "title": "Terminal", "tty": f"ttys{n:03d}", "ws": option("--workspace") or f"AAAAAAAA-0000-4000-8000-{n:012d}",
           "ws_ref": f"workspace:{n}", "cwd": option("--working-directory") or option("--cwd")}
    world["tabs"].append(new)
    save()
    print(f"OK {new['ref']} ({new['id']}) pane:1 workspace:{n}" if args[0] == "new-surface" else f"OK workspace:{n}")
elif args[0] in ("close-surface", "close-workspace"):
    key = option("--surface") or option("--workspace")
    world["tabs"] = [t for t in world["tabs"] if key not in (t["id"], t["ws"])]
    save()
    print("OK")
elif args[:2] == ["agent", "message"]:
    target = args[2] if args[2] != "--reply-to" else world["tabs"][0]["ref"]
    answer({"id": "message-1", "recipient_surface_id": tab(target)["id"], "body": sys.stdin.read()})
elif args[:2] == ["agent", "inbox"]:
    answer({"messages": [{"id": "message-1", "state": world.get("message", "delivered")}]})
elif args[0] == "send":
    t = tab(option("--surface"))
    if world["box"].get(t["id"], {}).get("state", "empty") != "empty":
        sys.exit("Error: the prompt holds a draft")
    world["screens"][t["id"]] = world.get("after_send", re.sub("Ask Codex to do anything", args[-1], json.loads(json.dumps(world["screens"][t["id"]]))))
    save()
elif args[0] == "send-key":
    t = tab(option("--surface"))
    world["screens"][t["id"]] = "• working\n\n› Ask Codex to do anything\n"
    save()
