"""The panel chat's agent: a headless `claude -p` child, supervised by the hub.

THE ARROW POINTS ONE WAY AND THAT IS WHY THIS FILE EXISTS. Claude Code is the
agent, `mcp_server.py` is a tool provider, the extension is the hands --
NOTHING IN A BROWSER EXTENSION CAN START A MODEL TURN. So a chat in the side
panel cannot be "the extension asks Claude something". It has to be "something
outside the browser holds a conversation and the panel is its front end", and
that something is this child.

MEASURED BEFORE IT WAS BUILT, because the whole design rests on one conjunction
that had never been tested: ONE process that remembers turn N at turn N+1 AND
can call parent-injected MCP tools on both turns. Verified from the SERVER's
side -- a dummy MCP server appending to a marker file -- rather than from the
child's prose, because a child claiming it called a tool is not evidence
(PRINCIPLES 8):

    init mcp_servers: [{'name': 'probe', 'status': 'connected', 'source': 'dynamic'}]
    turn1 result: 'OK'
    turn2 result: 'ZEBRA-0777'          <- the token was NOT restated in turn 2
    SAME session_id across turns: True  e18cab14-... e18cab14-...
    SERVER-SIDE MARKER rows: [{'note': 'turn1', 'pid': 33111, 'boot': ...},
                              {'note': 'turn2', 'pid': 33111, 'boot': ...}]

Note the `pid`/`boot`: the MCP server is spawned ONCE and persists for the life
of the child, so the chat attaches to the hub as ONE controller whose key and
tab ownership survive every turn. The `init` frame is re-emitted per turn, which
looked like a respawn until it was measured; it is not.

WHAT THE CHILD IS AND IS NOT ALLOWED
------------------------------------
`--tools ""` -- the chat gets the ChromeBridge MCP tools and NOTHING ELSE. No
Bash, no Edit, no Write, no Read, no WebFetch. This is not hygiene, it is the
whole threat model. The user accepted ONE escalation: a panel chat moves the bar
for STARTING a browser run from "has terminal access" to "can reach the browser
window". Handing that same chat a shell would move it to "can reach the browser
window" -> arbitrary code execution, which is a different and much larger
sentence that nobody agreed to. Phase 0 proved MCP tools survive `--tools ""`,
so the narrow version costs nothing.

`--strict-mcp-config` is load-bearing beyond hygiene. Without it the child picks
up an ambient `.mcp.json` -- and this repo has one at its root -- and starts a
SECOND chromebridge, which binds 8766 because the hub holds 8765, while the
extension's sweep already stopped at 8765. That is #17's "a live bridge nobody
talks to", arriving by the back door. CH4 pins the flag.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Awaitable, Callable, Optional

from core.utils.logger import Logger

logger = Logger()

# Set in the child's environment. Its `mcp_server.py` reads this and fills a
# BLANK tabId from a home tab of its own, so a chat the user is not watching
# cannot land an op on whatever they happen to be reading (see HOME TAB in
# mcp_server.py). Named rather than inferred: the hub is the only thing that
# sets it, so no other session's semantics can change.
ENV_PANEL_CHAT = "CHROMEBRIDGE_PANEL_CHAT"

# How long to wait for the child to exit after we close its stdin, and then
# after SIGTERM. MEASURED, not chosen (5 trials each, teardown only, no model
# turn in flight, `measure_exit.py`):
#
#   stdin-eof: n=5 exited=5 ms=[831, 871, 824, 828, 816]  max=871   median=828
#   sigterm:   n=5 exited=5 ms=[821, 777, 1237, 802, 771] max=1237  median=802
#
# 5/5 exited on stdin EOF alone, which is why that is the first move rather than
# a signal -- it lets the child finish writing whatever it was mid-way through.
# 3.0s is ~2.4x the worst observed teardown (1237ms) and is a bound on how long
# TEARDOWN may take before escalating; it decides nothing about the page and
# nothing about the conversation. The escalation chain means a child that
# ignores both still cannot outlive the hub.
#
# An earlier draft of this comment carried 44ms, because the constant was
# written before the measurement and the placeholder read plausibly. The real
# number is 19x that and 2000ms would have been 1.6x the worst case.
EXIT_GRACE_SEC = 3.0

# What the child is told about itself, once, before it calls anything. This is
# the `instructions=` lesson (#45) applied to the child: every tool docstring is
# read AFTER it has already chosen that tool, and this is the only text it reads
# first. Kept short because it is prefill on every turn of every chat.
SYSTEM_NOTE = (
    "You are ChromeBridge's side-panel assistant. The person you are talking to "
    "typed into a chat box in a Chrome extension side panel and is reading your "
    "replies there, so answer in short plain prose -- no markdown headings, no "
    "code fences unless they asked for code.\n"
    "You can drive their REAL Chrome through the chromebridge tools, with their "
    "real logins. You have NO shell, NO file access and NO web fetch: the browser "
    "tools are everything you have.\n"
    "Permission is PER ORIGIN and default deny. The first op on a new site is "
    "SUPPOSED to be refused -- that is the consent model working, not a failure. "
    "When it happens, tell the person which origin to allow in the side panel's "
    "Allowed sites, and stop. Do not retry in a loop.\n"
    "Omit tabId and your ops go to this chat's own tab, which is kept separate "
    "from whatever the person is reading."
)


def build_child_argv(mcp_config: str, allowed_tools: str,
                     claude_bin: str = "claude",
                     resume: Optional[str] = None) -> list:
    """The spawn shape, as a list, so a test can assert it without spawning.

    Separated from spawn() deliberately: the flags here are the security
    surface, and a check that has to start a real `claude` to read them would
    be slow enough that nobody runs it.
    """
    return [
        claude_bin, "-p",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        # REQUIRED with --output-format stream-json, not cosmetic: without it
        # the child refuses to start. Measured in Phase 0.
        "--verbose",
        "--mcp-config", mcp_config,
        "--strict-mcp-config",
        # PERSISTED, deliberately, and this reverses an earlier decision.
        # `--no-session-persistence` was right while there was no resume UI to
        # read a stored session back -- a second copy of the user's
        # conversation in ~/.claude that nothing could open is the
        # half-contract shape this codebase has deleted five times. There is a
        # reader now, and the owner asked for it knowing the consequence: a
        # panel chat appears in `claude --resume` beside their terminal
        # sessions.
        #
        # MEASURED before it was built on, with TWO SEPARATE PROCESSES,
        # because that is the real case -- the first child is dead by the time
        # the second starts. A token stated once in process 1 came back from
        # process 2 under `--resume <id>`, on the same session id. Without
        # that, "reopen an old chat" could only ever replay text at the user
        # while a fresh agent read it for the first time, which is a weaker
        # feature and one the panel would have to SAY rather than imply.
        #
        # Auto-compaction needs no flag: `--autocompact` defaults to `auto`,
        # so the child compacts on its own exactly like a terminal session.
        # The whole threat model. See the module docstring.
        "--tools", "",
        "--allowedTools", allowed_tools,
        # Nobody is at a terminal to answer a prompt, so anything that would
        # prompt is DENIED rather than hanging forever with the panel showing
        # "thinking" and no way to find out why.
        "--permission-prompts", "none",
        "--append-system-prompt", SYSTEM_NOTE,
    ] + (["--resume", resume] if resume else [])


def build_mcp_config(python: str, server: str, env: Optional[dict] = None) -> str:
    """The inline --mcp-config naming THIS repo's mcp_server.py.

    Inline rather than a file: a temp file is one more thing whose lifetime
    nobody owns, and the child reads this once at startup.
    """
    return json.dumps({
        "mcpServers": {
            "chromebridge": {
                "command": python,
                "args": [server],
                "env": env or {},
            }
        }
    })


class ChatSession:
    """One headless Claude Code child, its stdin, and its stream-json stdout.

    TURNS ARE SERIAL BY CONSTRUCTION. `send()` refuses while a turn is in
    flight rather than queueing: two prompts interleaved on one stdin produce
    one conversation with two half-answers, and the panel can simply say "it is
    still working" -- which is true, checkable, and better than a queue whose
    depth is another number nobody measured.
    """

    def __init__(self, argv: list, cwd: str, env: dict,
                 emit: Callable[[dict], Awaitable[None]]):
        self._argv = argv
        self._cwd = cwd
        self._env = env
        self._emit = emit
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.Task] = None
        self._stderr_reader: Optional[asyncio.Task] = None
        self._busy = False
        self._turns = 0
        self._interrupts = 0
        self._spend = 0.0
        # Last few stderr lines, so a child that dies at startup can SAY why
        # instead of the panel showing a chat that never answers. #86's lesson
        # about a harness whose child's stderr went to /dev/null.
        self._stderr_tail: list = []
        self.session_id: Optional[str] = None

    # ---- lifecycle --------------------------------------------------------
    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def turns(self) -> int:
        return self._turns

    async def start(self) -> None:
        self._proc = await asyncio.create_subprocess_exec(
            *self._argv, cwd=self._cwd, env=self._env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._reader = asyncio.create_task(self._read_loop())
        self._stderr_reader = asyncio.create_task(self._read_stderr())
        logger.info(f"panel chat: spawned agent pid={self._proc.pid}")

    async def stop(self) -> None:
        """Close stdin, then escalate. A child must never outlive the hub.

        Measured: closing stdin alone is enough, 5/5 trials, median 828ms --
        see EXIT_GRACE_SEC. That is why stdin is the first move rather than a
        signal: it lets the child finish writing whatever it was mid-way
        through, and it is also what makes an ORPHAN impossible if the hub is
        SIGKILLed, because the pipe closes with the parent either way.
        """
        for t in (self._reader, self._stderr_reader):
            if t is not None:
                t.cancel()
        self._reader = self._stderr_reader = None
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            if p.stdin is not None and not p.stdin.is_closing():
                p.stdin.close()
        except Exception:
            pass
        for escalate in (None, p.terminate, p.kill):
            if escalate is not None:
                try:
                    escalate()
                except Exception:
                    pass
            try:
                await asyncio.wait_for(p.wait(), timeout=EXIT_GRACE_SEC)
                return
            except (asyncio.TimeoutError, ProcessLookupError):
                continue
        logger.warn("panel chat: agent did not exit after SIGKILL")

    # ---- a turn -----------------------------------------------------------
    async def send(self, text: str) -> bool:
        """Write one user turn. False when a turn is already in flight."""
        if not self.alive or self._busy:
            return False
        frame = {"type": "user", "message": {"role": "user",
                 "content": [{"type": "text", "text": text}]}}
        self._busy = True
        self._turns += 1
        try:
            self._proc.stdin.write((json.dumps(frame) + "\n").encode())
            await self._proc.stdin.drain()
        except Exception as e:
            self._busy = False
            await self._emit({"kind": "error",
                              "text": f"could not reach the chat agent: {e}"})
            return False
        return True

    async def interrupt(self) -> bool:
        """End the turn in flight and KEEP the conversation. False if idle.

        NOT `stop()`. That closes stdin and kills the child. The whole point of
        stopping is usually to say "not that, do this instead", which needs the
        next turn to remember the last five.

        THE ORIGINAL REASON HERE IS NOW FALSE AND THE CONCLUSION IS NOT. It
        said a kill is unrecoverable because the child runs
        `--no-session-persistence`; #142 reversed that flag, so a killed child
        CAN be resumed and the context is no longer lost either way. What
        survives the correction is cost: an interrupt keeps the live child, so
        the next turn starts immediately, where kill-then-resume pays a process
        spawn and a replay of the session on every Stop. Resume is the recovery
        path for a child that died; it is not a reason to kill one on purpose.

        MEASURED rather than assumed, because the protocol is a compiled binary
        and could not be read (scratchpad probes `interrupt.py` / `irq2.py`):
          - the child answers `control_response {subtype: success}` for the
            matching request_id, and the turn ends `error_during_execution`
            -- i.e. abandoned, which is what an interrupt IS;
          - the child is STILL ALIVE afterwards;
          - a turn stating a token, a long turn interrupted, then a turn asking
            for the token back returns it, on ONE session_id. Context survives.

        `request_id` is per-call because the child echoes it back; a fixed one
        would make two overlapping stops indistinguishable in the reply.
        """
        if not self.alive or not self._busy:
            return False
        self._interrupts += 1
        frame = {"type": "control_request",
                 "request_id": f"stop-{self._interrupts}",
                 "request": {"subtype": "interrupt"}}
        try:
            self._proc.stdin.write((json.dumps(frame) + "\n").encode())
            await self._proc.stdin.drain()
        except Exception as e:
            # Deliberately NOT clearing _busy: the turn may still be running,
            # and claiming it stopped when the write failed is the false
            # success this codebase refuses everywhere else.
            await self._emit({"kind": "error",
                              "text": f"could not reach the chat agent to stop it: {e}"})
            return False
        return True

    # ---- reading the child ------------------------------------------------
    async def _read_stderr(self) -> None:
        try:
            while self._proc is not None and self._proc.stderr is not None:
                line = await self._proc.stderr.readline()
                if not line:
                    return
                s = line.decode("utf-8", "replace").rstrip()
                if s:
                    self._stderr_tail.append(s)
                    del self._stderr_tail[:-10]
                    logger.debug(f"panel chat stderr: {s}")
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _read_loop(self) -> None:
        """Turn the child's stream-json into panel events.

        WHAT IS SHOWN AND WHY. Assistant text goes out as it arrives, so a long
        browser task is visibly working rather than a spinner; a tool_use goes
        out as a compact status line naming the tool, which is the same thing
        the Activity feed already does for the terminal session. The `result`
        frame ENDS the turn and is emitted only when the turn produced no
        assistant text at all -- in practice `result` repeats the last
        assistant message, and printing it twice reads as the agent saying
        everything twice.
        """
        said = False
        try:
            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    break
                try:
                    f = json.loads(line.decode("utf-8", "replace"))
                except json.JSONDecodeError:
                    continue
                t = f.get("type")
                if t == "system" and f.get("subtype") == "init":
                    _sid = f.get("session_id")
                    if _sid and _sid != self.session_id:
                        self.session_id = _sid
                        # The panel stores this and hands it back to reopen the
                        # chat. Emitted rather than returned, because the id is
                        # only known once the child has started talking.
                        await self._emit({"kind": "session", "session_id": _sid})
                    continue
                # COMPACTION. Matched on the subtype CONTAINING "compact"
                # rather than on an exact name: the measured frame set is open
                # (three of six kinds on a trivial turn were ones we did not
                # know about), and a boundary we fail to recognise is a
                # conversation that silently loses its early half with nothing
                # in the transcript saying so.
                if t == "system" and "compact" in str(f.get("subtype") or ""):
                    await self._emit({"kind": "compact"})
                    continue
                if t == "assistant":
                    for b in (f.get("message") or {}).get("content") or []:
                        if b.get("type") == "text" and (b.get("text") or "").strip():
                            said = True
                            await self._emit({"kind": "assistant",
                                              "text": b["text"].strip()})
                        elif b.get("type") == "tool_use":
                            await self._emit({"kind": "tool", "text": _tool_label(b)})
                    continue
                # A TOOL THAT FAILED, SAID WHEN IT FAILS. The child reports
                # each result as a `user` frame carrying tool_result blocks,
                # and this loop ignored them entirely -- so `-> navigate <url>`
                # scrolled past looking healthy whether it worked or was
                # refused, and the only sign was prose at the END of the turn.
                # Watched live: a gate refusal mid-task is exactly the thing
                # the person needs to read EARLY, because they are the only one
                # who can grant the origin.
                # ONLY FAILURES. A successful result is the whole page listing
                # -- tens of thousands of characters -- and printing it would
                # drown the conversation it is meant to explain.
                if t == "user":
                    for b in (f.get("message") or {}).get("content") or []:
                        if b.get("type") != "tool_result" or not b.get("is_error"):
                            continue
                        c = b.get("content")
                        if isinstance(c, list):
                            c = " ".join(str(x.get("text") or "") for x in c
                                         if isinstance(x, dict))
                        c = " ".join(str(c or "").split())
                        if c:
                            await self._emit({"kind": "tool_error",
                                              "text": c[:400]})
                    continue
                if t == "result":
                    txt = (f.get("result") or "").strip()
                    if not said and txt:
                        await self._emit({"kind": "assistant", "text": txt})
                    if f.get("is_error"):
                        await self._emit({"kind": "error", "text": txt or "the turn failed"})
                    # WHAT IT COST. A panel chat is far easier to start than
                    # a terminal session -- that is the whole point of it --
                    # so spend is invisible in exactly the place it is easiest
                    # to run up. The child already reports it per turn and we
                    # were discarding it. MEASURED: a one-word reply came back
                    # at $0.0275, because the system prompt and tool schemas
                    # are cache-creation on turn 1.
                    # NOT SYNTHESISED. A child that reports no cost emits no
                    # cost line, rather than a confident 0.00 that is really
                    # "unknown" -- the direction this codebase refuses
                    # everywhere else.
                    usd = f.get("total_cost_usd")
                    if isinstance(usd, (int, float)):
                        self._spend += float(usd)
                        await self._emit({"kind": "cost", "turn_usd": float(usd),
                                          "total_usd": self._spend})
                    self._busy = False
                    said = False
                    await self._emit({"kind": "done"})
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.error(f"panel chat: read loop error: {e}")
        finally:
            # THE CHILD DIED. Say so rather than leaving the panel on
            # "thinking" for ever -- a channel that cannot report its own
            # silence is indistinguishable from a broken one (#69).
            if self._busy:
                self._busy = False
                tail = "; ".join(self._stderr_tail[-3:])
                # THE EXIT CODE, because without it three different problems
                # read as one sentence. Seen live on the first real task: the
                # panel said "exited mid-answer" and NOTHING else, because the
                # child wrote nothing to stderr -- so the one fact that was
                # knowable (how it ended) was the one fact not reported.
                #   0        it chose to stop -- its own limit, not a crash
                #   >0       it crashed, and `code` is what to look up
                #   negative killed by that signal (-9 is the OOM killer)
                # A code we cannot read is reported as unknown rather than
                # guessed at, which is this project's rule for every other
                # probe that cannot see.
                try:
                    rc = self._proc.returncode if self._proc is not None else None
                except Exception:
                    rc = None
                how = (f"exit code {rc}" if isinstance(rc, int) and rc >= 0
                       else f"killed by signal {-rc}" if isinstance(rc, int)
                       else "exit code unknown")
                why = "; ".join(x for x in (how, tail) if x)
                await self._emit({
                    "kind": "error",
                    "text": f"the chat agent exited mid-answer ({why}). "
                            "Ask again to start a fresh one — the transcript "
                            "above is kept, but it will not remember it.",
                })
                await self._emit({"kind": "done"})


def _tool_label(block: dict) -> str:
    """`mcp__chromebridge__read_page` -> `read_page`, plus the url if there is one.

    The prefix is ours and says nothing to the person reading the panel; the
    url is the one argument that tells them WHERE the agent went, which is the
    fact a user watching their own browser actually wants.
    """
    name = str(block.get("name") or "tool")
    for pre in ("mcp__chromebridge__", "mcp__"):
        if name.startswith(pre):
            name = name[len(pre):]
            break
    arg = (block.get("input") or {}).get("url")
    return f"{name} {arg}" if isinstance(arg, str) and arg else name


def make_workdir() -> str:
    """A cwd for the child that holds no `.mcp.json` and nothing of the user's.

    Two reasons, and the second is the one that matters. (1) `--strict-mcp-config`
    already ignores an ambient config, and a clean cwd means the flag is not the
    only thing standing between us and #17's second bridge. (2) The child's cwd
    is what a file tool would reach -- it has none today, and a directory chosen
    so that a future one would land in a scratch dir rather than in the user's
    repo is the cheap half of that decision.
    """
    return tempfile.mkdtemp(prefix="chromebridge-chat-")


def drop_workdir(path: Optional[str]) -> None:
    if path and os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
