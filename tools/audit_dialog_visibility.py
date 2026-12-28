"""Does a native JS dialog still RENDER to the user when we enable the CDP
Page domain on that tab?

OPEN.md 26 blocks on this one fact. `dismiss_dialog` can only ever work if
`Page.enable` has run BEFORE the dialog opens (enable is renderer-bound and
hangs behind one), so the repair is to enable at attach -- and the objection to
enabling at attach was that Chrome might then route the dialog to the debugger
client and STOP drawing it, taking it away from the user. If that were true,
holding a dialog would freeze the tab with nothing on screen explaining why,
which is worse than today's hard wall.

Measured rather than read, because the two candidate behaviours are both
plausible and the prior art points the wrong way: Puppeteer and Playwright both
auto-dismiss dialogs by default, which is usually explained as "the native UI is
gone once you attach".

WHY NOT THE EXISTING RIGS. Headless Chrome answers dialogs by itself, and
`audit_frames_live.Rig` drives Playwright, which keeps its own CDP session with
Page enabled on every page it owns AND auto-dismisses. Both would answer the
question with their own behaviour. This launches a headed Chrome for Testing and
speaks raw CDP over a websocket so nothing else holds a Page session.

ARMS (all in one browser, same window, same focus state):
  baseline  no dialog                      -- what "nothing" looks like
  A         confirm(), Page NOT enabled    -- what a native dialog looks like
  B         confirm(), Page ENABLED (raw CDP)
  C         confirm(), Page ENABLED via chrome.debugger  <- our actual path

Visibility is decided by pixel difference against the baseline in the region
Chrome draws a tab-modal dialog into, and BOTH numbers are printed so the
separation is visible rather than hidden behind a verdict.

  python tools/audit_dialog_visibility.py --selftest   # prove it can fire
  python tools/audit_dialog_visibility.py
"""
import asyncio, json, os, shutil, subprocess, sys, time, urllib.request

try:
    import websockets
except ImportError:
    print("needs websockets (it is in requirements.txt)"); sys.exit(2)
try:
    from PIL import Image, ImageChops, ImageStat
except ImportError:
    print("needs pillow (it is in requirements.txt)"); sys.exit(2)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.expanduser(
    "~/Library/Caches/ms-playwright/chromium-1243/chrome-mac-arm64/"
    "Google Chrome for Testing.app")
CHROME = APP + "/Contents/MacOS/Google Chrome for Testing"
OUT = os.path.join(ROOT, "temp", "dialog_visibility")
PORT, HTTP_PORT = 9341, 8793
WX, WY, WW, WH = 0, 60, 1100, 760
# Chrome draws a tab-modal dialog centred near the top of the content area.
# Fractions of the captured rect, so the crop follows the window size.
BOX = (0.28, 0.12, 0.72, 0.36)

PAGE = ("data:text/html,<style>body{font:26px system-ui;padding:48px;"
        "background:%23fde68a}</style><h1>DIALOG PROBE PAGE</h1>")


# ---------------------------------------------------------------- screenshots
def shoot(name):
    p = os.path.join(OUT, name + ".png")
    subprocess.run(["screencapture", "-x", f"-R{WX},{WY},{WW},{WH}", p],
                   capture_output=True)
    return p if os.path.exists(p) else None


def box_delta(a, b):
    """Mean per-pixel difference inside the dialog region. ~0 means the two
    frames are the same there; a dialog appearing moves it by a lot."""
    if not (a and b):
        return None
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    if ia.size != ib.size:
        return None
    w, h = ia.size
    r = (int(BOX[0] * w), int(BOX[1] * h), int(BOX[2] * w), int(BOX[3] * h))
    d = ImageChops.difference(ia.crop(r), ib.crop(r))
    return round(sum(ImageStat.Stat(d).mean) / 3.0, 2)


# ---------------------------------------------------------------------- CDP
class CDP:
    def __init__(self, ws):
        self.ws, self.n, self.pending, self.events = ws, 0, {}, []

    def send_nowait(self, method, params=None, sid=None):
        self.n += 1
        i = self.n
        m = {"id": i, "method": method, "params": params or {}}
        if sid:
            m["sessionId"] = sid
        fut = asyncio.get_event_loop().create_future()
        self.pending[i] = fut
        asyncio.create_task(self.ws.send(json.dumps(m)))
        return fut

    async def send(self, method, params=None, sid=None, timeout=5.0):
        return await asyncio.wait_for(self.send_nowait(method, params, sid), timeout)

    async def pump(self):
        try:
            async for raw in self.ws:
                m = json.loads(raw)
                if "id" in m and m["id"] in self.pending:
                    f = self.pending.pop(m["id"])
                    if not f.done():
                        f.set_result(m)
                else:
                    self.events.append(m)
        except Exception:
            pass


def launch(profile, extra=()):
    shutil.rmtree(profile, ignore_errors=True)
    os.makedirs(profile, exist_ok=True)
    p = subprocess.Popen(
        [CHROME, f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}",
         "--no-first-run", "--no-default-browser-check",
         f"--window-position={WX},{WY}", f"--window-size={WW},{WH}",
         *extra, PAGE],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            return p, json.load(urllib.request.urlopen(
                f"http://127.0.0.1:{PORT}/json/version",
                timeout=1))["webSocketDebuggerUrl"]
        except Exception:
            time.sleep(0.25)
    p.kill()
    return p, None


async def tab(c):
    r = await c.send("Target.createTarget", {"url": PAGE})
    t = r["result"]["targetId"]
    r = await c.send("Target.attachToTarget", {"targetId": t, "flatten": True})
    return t, r["result"]["sessionId"]


async def arm(c, enable, label, base):
    t, s = await tab(c)
    await asyncio.sleep(1.1)
    if enable:
        await c.send("Page.enable", {}, sid=s, timeout=5)
    n0 = len(c.events)
    ev = c.send_nowait("Runtime.evaluate",
                       {"expression": "confirm('%s')" % label}, sid=s)
    await asyncio.sleep(1.6)
    shot = shoot(label)
    res = {"page_enabled": enable,
           "held_open": not ev.done(),
           "event_fired": any(e.get("method") == "Page.javascriptDialogOpening"
                              for e in c.events[n0:]),
           "box_delta_vs_baseline": box_delta(base, shot),
           "shot": shot}
    if not ev.done():                       # leave the browser clean
        try:
            await c.send("Page.enable", {}, sid=s, timeout=3)
            await c.send("Page.handleJavaScriptDialog", {"accept": False}, sid=s, timeout=3)
        except Exception:
            pass
    try:
        await c.send("Target.closeTarget", {"targetId": t}, timeout=4)
    except Exception:
        pass
    await asyncio.sleep(0.4)
    return res


# ------------------------------------------------------- chrome.debugger arm
EXT_MANIFEST = json.dumps({
    "manifest_version": 3, "name": "dlg probe", "version": "1.0",
    "permissions": ["debugger", "tabs", "scripting"],
    "host_permissions": ["<all_urls>"],
    "background": {"service_worker": "bg.js"}})

EXT_BG = r"""
const seen = [];
chrome.debugger.onEvent.addListener((s, m, p) => {
  if (m === "Page.javascriptDialogOpening") seen.push(p);
});
async function run(tabId) {
  const t = { tabId };
  const note = async (s) => { try { await chrome.scripting.executeScript({
      target:{tabId}, world:"MAIN",
      func:(x)=>{document.getElementById("out").textContent=x;}, args:[s]});
    } catch(e){} };
  try {
    await chrome.debugger.attach(t, "1.3");
    await chrome.debugger.sendCommand(t, "Page.enable", {});
    await note("ATTACHED + Page.enable OK");
    await new Promise(r => setTimeout(r, 800));
    chrome.scripting.executeScript({ target:{tabId}, world:"MAIN",
      func: () => { window.__r = confirm("EXT ARM"); } });   // blocks: no await
    await new Promise(r => setTimeout(r, 6000));
    let h; try {
      await chrome.debugger.sendCommand(t, "Page.handleJavaScriptDialog", {accept:false});
      h = "handle SUCCEEDED";
    } catch (e) { h = "handle FAILED: " + e.message; }
    await new Promise(r => setTimeout(r, 400));
    await note("RESULT event_fired=" + seen.length +
               " msg=" + JSON.stringify(seen[0] && seen[0].message) + " | " + h);
  } catch (e) { await note("EXT ERROR: " + e.message); }
}
let started = false;                 // MV3 workers are lazy: poll, don't listen
setInterval(async () => {
  if (started) return;
  const t = (await chrome.tabs.query({})).find(
      x => x.url && x.url.includes("dlgtest") && x.status === "complete");
  if (t) { started = true; run(t.id); }
}, 400);
"""

EXT_PAGE = ("<!doctype html><meta charset=utf-8><title>ext dialog probe</title>"
            "<style>body{font:24px system-ui;padding:44px;background:#bbf7d0}"
            "#out{font:19px ui-monospace;background:#fff;padding:14px;"
            "margin-top:24px;border-radius:8px}</style>"
            "<h1>EXTENSION PATH &mdash; chrome.debugger</h1>"
            "<div id=out>waiting for the extension&hellip;</div>")


async def extension_arm():
    """The arm that decides it: ChromeBridge attaches with chrome.debugger, not
    with a raw debugging port, and that is a different client API."""
    ext = os.path.join(OUT, "ext")
    os.makedirs(ext, exist_ok=True)
    open(os.path.join(ext, "manifest.json"), "w").write(EXT_MANIFEST)
    open(os.path.join(ext, "bg.js"), "w").write(EXT_BG)
    open(os.path.join(ext, "page.html"), "w").write(EXT_PAGE)
    httpd = subprocess.Popen([sys.executable, "-m", "http.server", str(HTTP_PORT)],
                             cwd=ext, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    proc, wsurl = launch(os.path.join(OUT, "profile_ext"),
                         extra=[f"--disable-extensions-except={ext}",
                                f"--load-extension={ext}"])
    res = {}
    try:
        if not wsurl:
            return {"error": "no debugging endpoint"}
        async with websockets.connect(wsurl, max_size=None) as ws:
            c = CDP(ws)
            asyncio.create_task(c.pump())
            await asyncio.sleep(4.0)            # let the worker register
            base = shoot("C_baseline")
            t, s = await tab(c)
            await c.send("Page.navigate",
                         {"url": f"http://127.0.0.1:{HTTP_PORT}/page.html?dlgtest=1"},
                         sid=s, timeout=8)
            await asyncio.sleep(4.0)            # attach + enable + fire
            shot = shoot("C_page_enabled_via_chrome_debugger")
            res["box_delta_vs_baseline"] = box_delta(base, shot)
            res["shot_dialog_up"] = shot
            await asyncio.sleep(6.0)            # extension handles it
            res["shot_after_handle"] = shoot("C_after_handle")
    finally:
        proc.terminate()
        httpd.terminate()
        time.sleep(0.8)
    return res


# -------------------------------------------------------------------- driver
async def run(selftest):
    os.makedirs(OUT, exist_ok=True)
    proc, wsurl = launch(os.path.join(OUT, "profile"))
    out = {}
    try:
        if not wsurl:
            print("FAILED: chrome never exposed a debugging endpoint"); return 2
        async with websockets.connect(wsurl, max_size=None) as ws:
            c = CDP(ws)
            asyncio.create_task(c.pump())
            await asyncio.sleep(2.0)
            base = shoot("baseline")
            out["baseline"] = base
            # FIRING PROOF: two frames with no dialog must read ~0, or a large
            # delta in the arms would prove nothing.
            await asyncio.sleep(0.6)
            out["control_no_dialog_delta"] = box_delta(base, shoot("baseline2"))
            out["A_page_disabled"] = await arm(c, False, "A_page_disabled", base)
            if not selftest:
                out["B_page_enabled"] = await arm(c, True, "B_page_enabled", base)
    finally:
        proc.terminate()
        time.sleep(0.8)

    if not selftest:
        out["C_chrome_debugger"] = await extension_arm()

    print(json.dumps(out, indent=2))

    ctl = out.get("control_no_dialog_delta")
    a = (out.get("A_page_disabled") or {}).get("box_delta_vs_baseline")
    if ctl is None or a is None:
        print("\nSELFTEST FAILED: could not capture the screen"); return 1
    if not (ctl < 1.0 < a):
        print(f"\nSELFTEST FAILED: detector does not discriminate "
              f"(no-dialog {ctl}, dialog {a}) -- every number below is worthless")
        return 1
    print(f"\nselftest OK: no-dialog delta {ctl}, native-dialog delta {a} "
          f"-- the detector reports both states")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run("--selftest" in sys.argv)))
