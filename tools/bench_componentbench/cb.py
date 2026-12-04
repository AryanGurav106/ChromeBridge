#!/usr/bin/env python3
"""The agent-facing half of the ComponentBench arm.

One invocation = one ChromeBridge tool call against the task page. The tool
names and argument names are the REAL ones from `mcp_server.py`; `tabId` is
supplied by the daemon, which owns the tab.

    cb.py start <task_id>            open the task page, print the goal
    cb.py read_page                  the element listing
    cb.py read_page '{"format":"flat"}'
    cb.py find '{"query":"Shipping"}'
    cb.py query_elements '{"selector":"[role=tab]"}'
    cb.py computer '{"action":"left_click","ref":"ref_12"}'
    cb.py form_input '{"ref":"ref_5","value":"Orion"}'
    cb.py status                     calls used / budget
    cb.py end                        close the episode, print the verdict

Success is decided by the DOM success banner, never by saying you are done.
After any action that completes the task the result says so; stop there.
"""
from __future__ import annotations

import json
import os
import socket
import sys

PORT = int(os.environ.get("CB_BENCH_PORT", "8931"))
CMDS = {"start", "status", "end", "ping", "quit"}


def rpc(req: dict) -> dict:
    s = socket.create_connection(("127.0.0.1", PORT), timeout=300)
    try:
        s.sendall((json.dumps(req) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    finally:
        s.close()
    if not buf.strip():
        return {"ok": False, "result": "daemon closed the connection with no reply"}
    return json.loads(buf.decode())


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    verb = sys.argv[1]
    raw = sys.argv[2] if len(sys.argv) > 2 else None

    if verb == "start":
        if not raw:
            print("usage: cb.py start <task_id>")
            return 2
        r = rpc({"cmd": "start", "task_id": raw})
        if not r.get("ok"):
            print("ERROR:", r.get("result"))
            return 1
        print(f"TASK {r['task_id']}\nURL  {r['url']}\nBUDGET {r['max_calls']} tool calls")
        p = r.get("painted_ms", -1)
        # UNKNOWN is never reported as ready: a page that never painted and a
        # page that painted instantly must not read the same (#77).
        print("PAGE  rendered after %dms" % p if p >= 0 else
              "PAGE  WARNING: the runner did not render within the wait; "
              "observe before acting")
        print("\nGOAL:\n" + r["goal"])
        return 0

    if verb in CMDS:
        r = rpc({"cmd": verb})
        print(json.dumps(r, indent=1, ensure_ascii=False))
        return 0 if r.get("ok") else 1

    # Anything else is a tool name; the daemon decides whether it is allowed.
    try:
        args = json.loads(raw) if raw else {}
    except json.JSONDecodeError as e:
        print(f"BAD JSON for arguments: {e}\nGot: {raw}")
        return 2
    r = rpc({"cmd": "call", "tool": verb, "args": args})
    print(r.get("result", ""))
    if r.get("note"):
        print(r["note"])
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
