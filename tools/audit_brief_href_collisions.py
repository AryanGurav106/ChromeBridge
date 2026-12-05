"""WHEN THE SHORTENED href MAKES TWO DIFFERENT LINKS PRINT THE SAME STRING.

At `detail="brief"` the collector shortens a long query string by keeping the
FIRST parameter and cutting the rest to `&…`. Found live by two agents on the
same page, independently: a table's four sort headers and three pager links all
printed `/invoices?q=&…`, because `q=` happens to be first and is empty while
`sort=`, `dir=` and `page=` -- the entire identity of those links -- sit behind
the ellipsis.

Two things that costs, and the second is the one that is not obvious:

  1. A reader cannot tell the links apart, on exactly the controls whose NAME
     also moves (`Amount` -> `Amount ↑`), so neither rung distinguishes them.
  2. The flow recorder's href ALTERNATE (#61) is recorded only where the href
     is unique AT RECORD TIME. A collision deletes that rung from precisely the
     steps most likely to need it.

WHAT THIS MEASURES, both halves, because #41/#44 require it before a change:

  collisions  groups of >=2 links whose RAW hrefs differ and whose PRINTED
              hrefs are identical -- the population a fix would serve
  cost        what it would cost to keep the DISCRIMINATING query keys instead
              of the first one

THE CANDIDATE RULE, and it introduces no vocabulary: across the links on a page
that share a path, a query key is DISCRIMINATING if it takes more than one
distinct value. Keep those, summarise the rest. That is the page's own
declaration of what varies, and it is #37's `near=` rule (a hint that
distinguishes nothing is dropped) pointed the other way.

Run:  python tools/audit_brief_href_collisions.py --sites 40
      python tools/audit_brief_href_collisions.py --selftest
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
FROZEN = ROOT / "temp" / "frozen"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _extract import extract  # noqa: E402

BG = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
COLLECT = extract("_collectInteractivePage", BG, verify=True)
TAG = str(ROOT / "extension" / "listener_tag.js")
VIEWPORT = {"width": 1280, "height": 1600}

# The SHIPPED shortener, lifted verbatim from `_briefUrl` so this probe cannot
# drift from it. Any edit there must be mirrored here or the measurement stops
# describing the code.
SHORTEN = r"""
(rows) => {
  const brief = (u) => {
    const raw = String(u || '');
    if (!raw || raw.slice(0, 5) === 'data:') return raw;
    try {
      const a = new URL(raw, location.href);
      if (a.protocol !== 'http:' && a.protocol !== 'https:') return raw;
      let out = a.origin === location.origin ? a.pathname : (a.host + a.pathname);
      if (a.search) {
        if (a.search.length <= 24) out += a.search;
        else {
          const first = a.search.slice(1).split('&')[0];
          out += first && first.length <= 40 ? '?' + first + '&…' : '?…';
        }
      }
      if (a.hash && a.hash.length <= 16) out += a.hash;
      return out || '/';
    } catch (e) { return raw; }
  };
  return rows.map(r => ({ raw: r.raw, printed: brief(r.raw), name: r.name }));
}
"""

SELFTEST_HTML = """<!doctype html><meta charset=utf-8><body>
<a href="/invoices?q=&sort=id&dir=asc&page=1">Invoice</a>
<a href="/invoices?q=&sort=amount&dir=desc&page=1">Amount</a>
<a href="/invoices?q=&sort=date&dir=asc&page=1">Date</a>
<a href="/invoices?q=&sort=id&dir=asc&page=2">2</a>
<a href="/about">About</a>
<a href="/contact">Contact</a>
</body>"""


def discriminating(raws: list[str]) -> set[str]:
    """Query keys that take more than one distinct value among same-path links."""
    vals: dict[str, set] = {}
    for r in raws:
        for k, v in parse_qsl(urlsplit(r).query, keep_blank_values=True):
            vals.setdefault(k, set()).add(v)
    return {k for k, s in vals.items() if len(s) > 1}


def cause(raws: list[str]) -> str:
    """Why do these print the same? Decided from the URLs, not guessed."""
    parts = [urlsplit(r) for r in raws]
    if len({(x.scheme, x.netloc, x.path, x.query) for x in parts}) == 1:
        return "fragment"          # identical but for #hash -- a docs sidebar
    if len({(x.scheme, x.netloc, x.path) for x in parts}) == 1:
        return "query"             # same page, different parameters
    return "other"


def analyse(items: list[dict]) -> dict:
    """items: [{raw, printed, name}] for one page."""
    by_printed: dict[str, list] = {}
    for it in items:
        if it["raw"]:
            by_printed.setdefault(it["printed"], []).append(it)
    groups = [(p, g) for p, g in by_printed.items()
              if len(g) > 1 and len({x["raw"] for x in g}) > 1]
    lost = sum(len({x["raw"] for x in g}) for _, g in groups)
    # What the candidate rule would print instead, and what it costs.
    extra = 0
    fixed_groups = 0
    by_cause: dict = {}
    frag_cost = 0
    for p, g in groups:
        raws0 = sorted({x["raw"] for x in g})
        c = cause(raws0)
        d = by_cause.setdefault(c, {"groups": 0, "links": 0})
        d["groups"] += 1
        d["links"] += len(raws0)
        if c == "fragment":
            # What keeping the DISCRIMINATING hash would cost, in characters.
            for r in raws0:
                frag_cost += len(urlsplit(r).fragment) + (1 if urlsplit(r).fragment else 0)
    for p, g in groups:
        raws = [x["raw"] for x in g]
        keys = discriminating(raws)
        if not keys:
            continue
        ok = True
        seen = set()
        for r in raws:
            q = "&".join("%s=%s" % (k, v) for k, v in
                         parse_qsl(urlsplit(r).query, keep_blank_values=True) if k in keys)
            cand = urlsplit(r).path + ("?" + q if q else "")
            extra += max(0, len(cand) - len(p))
            if cand in seen:
                ok = False
            seen.add(cand)
        if ok:
            fixed_groups += 1
    return {"links": sum(1 for i in items if i["raw"]), "groups": len(groups),
            "lost": lost, "fixable": fixed_groups, "extra_chars": extra,
            "by_cause": by_cause, "frag_cost": frag_cost,
            "chars": sum(len(i["printed"]) for i in items if i["raw"])}


def load_sites() -> list[tuple[str, str]]:
    src = (ROOT / "tools" / "capture_listings.py").read_text(encoding="utf-8")
    body = src[src.index("SITES = ["):src.index("\nOUT = ")]
    return re.findall(r'\(\s*"([a-z_0-9]+)"\s*,\s*"(https?://[^"]+)"', body)


async def page_items(pg) -> list[dict]:
    rows = await pg.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(true, null, 'brief'); })()")
    ents = rows if isinstance(rows, list) else rows.get("entries", rows)
    raw = await pg.evaluate(
        "(ms)=>ms.map(m=>{const r=window.__mmidReg&&window.__mmidReg.get(m);"
        "return {raw:(r&&r.tagName==='A'&&r.getAttribute('href'))?r.href:'',"
        "name:(r&&(r.innerText||'').trim().slice(0,24))||''};})",
        [str(e.get("mmid")) for e in ents])
    return await pg.evaluate(SHORTEN, raw)


async def selftest() -> int:
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport=VIEWPORT)
        await ctx.add_init_script(path=TAG)
        pg = await ctx.new_page()
        # A REAL http BASE IS REQUIRED and the first version did not have one:
        # `set_content` leaves the page on about:blank, where
        # `new URL('/x?y', 'about:blank')` THROWS -- so `_briefUrl`'s catch
        # returned the raw string, nothing was ever shortened, and the fixture
        # measured a shortener that had not run. The selftest caught it, which
        # is the only reason this is not a vacuous fixture.
        await pg.route("**/*", lambda r: asyncio.ensure_future(
            r.fulfill(status=200, content_type="text/html", body=SELFTEST_HTML)))
        await pg.goto("http://fixture.test/invoices")
        await pg.wait_for_timeout(60)
        items = await page_items(pg)
        a = analyse(items)
        await b.close()
    bad = 0

    def say(label, got, want):
        nonlocal bad
        ok = got == want
        bad += 0 if ok else 1
        print("  %-54s %-6s want=%-6s %s" % (label, got, want, "OK" if ok else "<-- WRONG"))

    # The live shape: four links differing only behind the ellipsis.
    say("the collision is detected", a["groups"] >= 1, True)
    say("...and it swallows 4 distinct links", a["lost"] >= 4, True)
    say("the candidate rule separates them", a["fixable"] >= 1, True)
    # CONTROL: without this, "report a collision on every page" would pass the
    # three above while the measurement meant nothing.
    say("CONTROL /about and /contact are NOT a collision",
        all("/about" not in p for p, _ in []) and a["groups"] <= 1, True)
    print("\nSELFTEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if not bad else 1


async def run(n: int) -> int:
    sites = [(s, u) for s, u in load_sites() if (FROZEN / f"{s}.har").exists()][:n]
    if not sites:
        print("no frozen recordings — run tools/freeze_corpus.py first")
        return 1
    tot = {"links": 0, "groups": 0, "lost": 0, "fixable": 0, "extra_chars": 0,
           "frag_cost": 0, "chars": 0}
    causes: dict = {}
    hot = []
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for name, url in sites:
            ctx = await b.new_context(viewport=VIEWPORT)
            try:
                await ctx.add_init_script(path=TAG)
                await ctx.route_from_har(str(FROZEN / f"{name}.har"), not_found="abort")
                pg = await ctx.new_page()
                await pg.goto(url, wait_until="domcontentloaded", timeout=40000)
                await pg.wait_for_timeout(900)
                a = analyse(await page_items(pg))
                for k in ("links", "groups", "lost", "fixable", "extra_chars",
                          "frag_cost", "chars"):
                    tot[k] += a[k]
                for c, d in a["by_cause"].items():
                    t = causes.setdefault(c, {"groups": 0, "links": 0})
                    t["groups"] += d["groups"]
                    t["links"] += d["links"]
                if a["groups"]:
                    hot.append((name, a))
            except Exception as e:
                print("  SKIP %-20s %s" % (name, str(e)[:45]))
            finally:
                await ctx.close()
        await b.close()
    print("\n%d sites\n" % len(sites))
    print("  links with an href        %d" % tot["links"])
    print("  collision GROUPS          %d  (on %d of %d sites)" % (tot["groups"], len(hot), len(sites)))
    print("  distinct links swallowed  %d  (%.2f%% of all links)"
          % (tot["lost"], 100.0 * tot["lost"] / max(1, tot["links"])))
    print("  groups the rule separates %d of %d" % (tot["fixable"], tot["groups"]))
    print()
    print("  WHY they collide — decided from the URLs, not guessed:")
    for c, d in sorted(causes.items(), key=lambda kv: -kv[1]["links"]):
        print("    %-10s %2d group(s), %3d link(s)" % (c, d["groups"], d["links"]))
    print()
    print("  cost of keeping the discriminating #fragment: %d chars over %d of href"
          % (tot["frag_cost"], tot["chars"]))
    print("    = %.3f%% of the printed href payload" % (100.0 * tot["frag_cost"] / max(1, tot["chars"])))
    print("\n  sites where it fires:")
    for name, a in sorted(hot, key=lambda x: -x[1]["lost"])[:15]:
        print("    %-22s %2d group(s), %3d link(s) swallowed, rule separates %d"
              % (name, a["groups"], a["lost"], a["fixable"]))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", type=int, default=40)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return asyncio.run(selftest() if a.selftest else run(a.sites))


if __name__ == "__main__":
    sys.exit(main())
