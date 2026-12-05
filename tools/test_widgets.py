"""Widget-zoo regression suite — the shapes that fixture-green changes got WRONG live.

Motivation: twice in one session a change passed every gap check and broke a real page
(a dead-duplicate detector that never fired on select2; an aria-controls scoping change
that emptied select2's option pool). Both surprises lived in the same neighbourhood:
aria-controls resolution, popover shape, and what counts as a widget's backing control.
This suite reproduces those shapes offline and asserts behaviour, so the next change in
that area is caught here instead of on a live page.

Runs the REAL page-side functions extracted from extension/background.js, same technique
as test_gaps.py. PASS/FAIL (unlike test_gaps.py, which is an inventory).

Run:  python tools/test_widgets.py
"""

import asyncio
import json
import re
import sys
from pathlib import Path

from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _extract import extract as _shared_extract  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
try:
    # W13 prints a Japanese label. Without this the SUITE dies on cp1252 partway
    # through, which the runner reports as a failed suite — indistinguishable from
    # a real check failure, and it cost a diagnosis. Every other suite has this.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
BG = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")


def extract(name: str) -> str:
    """Delegates to tools/_extract, which skips comments/strings/regexes.

    The brace counter this replaced also counted braces inside comments, so one
    `{` in prose silently sliced in the wrong amount of code and the failure
    surfaced somewhere unrelated.
    """
    return _shared_extract(name, BG, verify=True)


COLLECT = extract("_collectInteractivePage")
RECTP = extract("_rectForPage")
PICK = extract("_pickOptionPage")
CLICKP = extract("_clickPage")
EFFECT = extract("_clickEffectPage")
TYPESEARCH = extract("_typeIntoOpenPopoverSearchPage")
COUNTOPTS = extract("_countVisibleOptionsPage")
SELECTNATIVE = extract("_selectNativePage")
RADIOMATCH = extract("_radioMatchPage")
DETECTSUBMIT = extract("_detectSubmitPage")
DOMTEXT = extract("_domTextPage")
TYPETEXT = extract("_enterTextPage")

results = []


def check(name: str, ok: bool, detail: str = ""):
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


async def main():
    url = (ROOT / "tools" / "widget_zoo.html").as_uri()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 1600})
        await page.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await page.goto(url)
        await page.wait_for_timeout(250)

        raw = await page.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")

        def by_label(sub):
            return [e for e in raw if sub in json.dumps(e, default=str)]

        # ---- W1 / W1b: a CSRF token and a visible sibling input are NOT backing controls
        w1 = [e for e in raw if (e.get("label") or "") == "Choose a plan"]
        check("W1 hidden CSRF token is not adopted as a backing control",
              bool(w1) and not w1[0].get("backedBy"),
              f"backedBy={w1[0].get('backedBy') if w1 else 'ENTRY MISSING'}")
        # W1 USED TO ASSERT (unselected) HERE, on the strength of an English
        # wordlist. This trigger has NO structural placeholder signal: no
        # data-placeholder, no `placeholder` class token, no backing form control,
        # no trailing ellipsis — only the English words "Choose a plan". Measured
        # across 45 frozen sites with an interleaved drift control, the wordlist's
        # total effect on this flag was 14 against a drift floor of 14, i.e. noise;
        # its real cost was being a SOLE gate that works in the ~20 languages
        # somebody happened to list and silently fails in every other. Dropping the
        # flag here is the honest trade: `value="Choose a plan"` is what the page
        # renders, and the agent reads that as easily as we could have guessed it.
        check("W1 a text-only trigger reports what it displays, and does not GUESS"
              " placeholder state from an English wordlist",
              bool(w1) and not w1[0].get("unselected")
              and "Choose a plan" in json.dumps(w1[0], default=str),
              f"unselected={w1[0].get('unselected') if w1 else '?'}")
        w1b = [e for e in raw if (e.get("label") or "") == "Unit"]
        check("W1b visible sibling input is not adopted as a backing control",
              bool(w1b) and not w1b[0].get("backedBy"),
              f"backedBy={w1b[0].get('backedBy') if w1b else 'ENTRY MISSING'}")

        # ---- W1c: a genuine hidden <select> IS recognised, and suppresses (unselected)
        w1c = [e for e in raw if (e.get("label") or "") == "Alaska" and e.get("role") == "combobox"]
        check("W1c genuine hidden <select> recognised as backing (backed-by emitted)",
              bool(w1c) and bool(w1c[0].get("backedBy")),
              f"backedBy={w1c[0].get('backedBy') if w1c else 'ENTRY MISSING'}")
        check("W1c backed widget with a value is NOT flagged (unselected)",
              bool(w1c) and not w1c[0].get("unselected"),
              f"unselected={w1c[0].get('unselected') if w1c else None}")

        # ---- W2: the real search input wins over a leading "select all" checkbox
        r = await page.evaluate("(function(){ " + TYPESEARCH +
                                "; return _typeIntoOpenPopoverSearchPage('Ontario', '#w2-trigger'); })()")
        cb = await page.evaluate("document.getElementById('w2-all').checked")
        sv = await page.evaluate("document.getElementById('w2-search').value")
        check("W2 popover search picks the search input, not the first checkbox",
              bool(r and r.get("ok")) and sv == "Ontario" and cb is False,
              f"ok={r and r.get('ok')} search={sv!r} checkboxChecked={cb}")

        # ---- W10: the widening walk must not type into a DIFFERENT field
        await page.evaluate("document.getElementById('w10').style.display = 'block'")
        r10 = await page.evaluate("(function(){ " + TYPESEARCH +
                                 "; return _typeIntoOpenPopoverSearchPage('Heathrow', '#w10-trigger'); })()")
        v10 = await page.evaluate("document.getElementById('w10-other').value")
        await page.evaluate("document.getElementById('w10').style.display = 'none'")
        check("W10 a picker with no filter input refuses to type into a peer field",
              bool(r10) and r10.get("ok") is False and not v10,
              f"ok={r10 and r10.get('ok')} peerFieldValue={v10!r} msg={(r10 or {}).get('msg','')[:78]!r}")
        check("W10b ...and names the field it declined to touch",
              "Where else?" in ((r10 or {}).get("msg") or ""),
              f"msg={(r10 or {}).get('msg','')[:96]!r}")

        # ---- W3: aria-controls names the listbox; the sibling filter input must be found
        r3 = await page.evaluate("(function(){ " + TYPESEARCH +
                                 "; return _typeIntoOpenPopoverSearchPage('Grace', '#w3-trigger'); })()")
        f3 = await page.evaluate("document.getElementById('w3-filter').value")
        check("W3 filter input beside the aria-controls listbox is still reachable",
              bool(r3 and r3.get("ok")) and f3 == "Grace",
              f"ok={r3 and r3.get('ok')} filter={f3!r} msg={(r3 or {}).get('msg','')[:60]!r}")

        # ---- W4: foreign always-visible options must not make a closed combobox look open
        c4 = await page.evaluate("(function(){ " + COUNTOPTS +
                                 "; return _countVisibleOptionsPage('#w4-trigger'); })()")
        check("W4 foreign visible listbox does not inflate the option count",
              c4 == 0, f"count={c4} (expected 0 — w4's own popover is display:none)")

        # ---- W5: aria-controls pointing at the selection box must be rejected as scope
        r5 = await page.evaluate("(function(){ " + PICK +
                                 "; return _pickOptionPage('Gamma Option', '#w5-trigger'); })()")
        picked5 = await page.evaluate("window.__w5Picked || ''")
        check("W5 self-containing aria-controls rejected; picks a real option not a chosen tag",
              bool(r5 and r5.get("ok")) and picked5 == "Gamma Option",
              f"ok={r5 and r5.get('ok')} clicked={picked5!r} via={(r5 or {}).get('dbg',{}).get('via')}")

        # ---- W6: unrelated one-button dialog must not be chosen as the submit scope
        d6 = await page.evaluate("(function(){ " + DETECTSUBMIT +
                                 "; return _detectSubmitPage(\"#w6-field\"); })()")
        got_toast = bool(d6) and "Got it" in json.dumps(d6, default=str)
        check("W6 unrelated toast button is NOT returned as the submit target",
              not got_toast, f"detected={json.dumps(d6, default=str)[:80]}")

        # ---- W7: a clickable card with 2 inner buttons must survive the delegation drop
        w7 = [e for e in raw if "Deploy pipeline" in json.dumps(e, default=str)]
        check("W7 handler-only card with 2 inner buttons is not dropped as a delegation root",
              bool(w7), f"listed={bool(w7)}")

        # ---- W8: '#'-in-heading must survive the permalink strip
        txt = await page.evaluate("(function(){ " + DOMTEXT + "; return _domTextPage(); })()")
        # Assert against the OUTLINE section specifically, and by EXACT line. The first
        # version of this check used `"Working with C#" in txt`, which passed on the body
        # text and never looked at the outline at all — it would have stayed green with
        # the outline reading "Working with C" or "Working with C##".
        outline = txt.split("--- DOCUMENT OUTLINE")[-1] if "--- DOCUMENT OUTLINE" in txt else ""
        oline = next((l.strip() for l in outline.splitlines() if "Working with C" in l), "NOT FOUND")
        check("W8 heading 'Working with C#' keeps exactly one '#' in the outline",
              oline.endswith("h2: Working with C#"), f"outline line={oline!r}")

        # ---- W9: read_page ref_id ACTUALLY scopes to a subtree (was accepted + ignored) ----
        w9host = [e for e in raw if "Deploy pipeline" in json.dumps(e, default=str)
                  and e.get("tag") == "div"]
        if w9host:
            hid = w9host[0]["mmid"]
            scoped = await page.evaluate(
                "(function(){ " + COLLECT + "; return _collectInteractivePage(true, '" + hid + "'); })()")
            names = [(e.get("name") or e.get("label") or e.get("text") or "") for e in scoped]
            only_inside = all("pipeline" in n.lower() for n in names) and len(scoped) >= 2
            check("W9 ref_id scoping returns only the subtree's controls",
                  only_inside and len(scoped) < len(raw),
                  f"scoped={len(scoped)} of {len(raw)} -> {names[:4]}")
            check("W9 scoping excludes the host element itself",
                  all(e["mmid"] != hid for e in scoped))
        else:
            check("W9 ref_id scoping (host fixture present)", False, "W7 card missing")

        # ---- W10: an open dialog's TEXT reaches the listing (needed a screenshot before) ----
        await page.evaluate("""() => {
            const d = document.createElement('div');
            d.setAttribute('role','dialog'); d.setAttribute('aria-modal','true');
            d.style.cssText = 'position:fixed;left:10%;top:10%;width:80%;height:70%;background:#fff;border:1px solid #000;z-index:9999';
            d.innerHTML = '<h2>Confirm deletion</h2><p>This will permanently remove 3 items.</p><button>Cancel</button><button>Delete</button>';
            document.body.appendChild(d);
        }""")
        await page.wait_for_timeout(120)
        dlisting = await page.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()")
        check("W10 open dialog's body text is in the listing",
              "Dialog text:" in dlisting and "permanently remove 3 items" in dlisting,
              next((l.strip()[:80] for l in dlisting.splitlines() if l.startswith("Dialog text:")), "ABSENT"))
        check("W10 dialog text excludes its buttons (already listed individually)",
              "Dialog text:" in dlisting and "Cancel" not in dlisting.split("Dialog text:")[1][:200])

        # ---- W11: open widget whose aria-controls target holds no options (select2) ----
        c11 = await page.evaluate("(function(){ " + COUNTOPTS +
                                  "; return _countVisibleOptionsPage('#w11-trigger'); })()")
        check("W11 open widget with a wrong-but-real aria-controls still counts its options",
              c11 >= 3, f"count={c11} (expected >=3; scoping the count to aria-controls returns 0)")
        r11 = await page.evaluate("(function(){ " + PICK +
                                  "; return _pickOptionPage('Hawaii', '#w11-trigger'); })()")
        check("W11 pick succeeds on that widget",
              bool(r11 and r11.get("ok")) and "Hawaii" in str(r11.get("actual")),
              f"ok={r11 and r11.get('ok')} actual={(r11 or {}).get('actual')!r}")

        # ---- W12: a DISABLED control must not vanish -----------------------
        # demoqa's City field: a react-select container with pointer-events:none
        # until a State is chosen, rendering the visible text "Select City". It was
        # dropped outright, so "there is no city field" and "the city field unlocks
        # after you pick a state" were the SAME output — and that is what let find()
        # answer a city query with the State field. The tag-list guard did not save
        # it because the wrapper is a <div>; the guard is now structural (an
        # aria-disabled wrapper, or one containing a real form control).
        dp = await browser.new_page(viewport={"width": 1200, "height": 800})
        await dp.set_content(
            "<!DOCTYPE html><meta charset=utf-8><body style='margin:0'>"
            "<div class='css-3iigni-container' style='pointer-events:none;"
            "width:400px;height:38px'><div class='css-16xfy0z-control'"
            " style='width:400px;height:38px'><div class='css-hlgwow'>"
            "<div class='css-1jqq78o-placeholder'>Select City</div>"
            "<div><input id=ci role=combobox disabled style='width:2px'></div>"
            "</div></div></div></body>")
        await dp.wait_for_timeout(150)
        drows = await dp.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        _city = next((e for e in drows if "Select City" in str(e.get("near") or "")), None)
        check("W12 a disabled custom control is still listed, not dropped as noise",
              bool(_city), f"entries={[(e.get('tag'), e.get('near')) for e in drows]}")
        check("W12b ...and its disabled state is stated, so 'absent' and 'locked'"
              " are distinguishable",
              bool(_city) and bool(_city.get("disabled")),
              f"disabled={(_city or {}).get('disabled')}")
        await dp.close()

        # ---- W13: a PROMPT option is not a chosen value ---------------------
        # "empty value means prompt" assumes the author wrote value=""; on older and
        # e-commerce widgets they usually did not. Amazon ships
        # <option value="-1">Select</option>, so a page whose own buy box reads "To
        # buy, select" reported value="Select" as a CHOSEN size — in German and
        # Japanese alike. Measured on real sites: THREE of four select-backed prompts
        # used a sentinel rather than an empty value, so this is the older-web norm.
        # Structural and language-independent: first option, and either a
        # conventional sentinel value or value===text while siblings use codes.
        sp = await browser.new_page(viewport={"width": 1200, "height": 800})
        await sp.set_content(
            "<!DOCTYPE html><meta charset=utf-8><body style='margin:0'>"
            "<select id=amz><option value='-1'>Select</option>"
            "<option value='B01'>32W / 32L</option><option value='B02'>34W</option></select>"
            "<select id=jp><option value='-1'>選択</option>"
            "<option value='C1'>M</option><option value='C2'>L</option></select>"
            "<select id=txt><option value='Open this select menu'>Open this select menu</option>"
            "<option value='1'>One</option><option value='2'>Two</option></select>"
            # NEGATIVE CONTROL: a genuinely pre-selected first option must NOT be
            # flagged, or every default-selected dropdown reads as empty.
            "<select id=real><option value='B01'>32W / 32L</option>"
            "<option value='B02'>34W</option><option value='B03'>36W</option></select>"
            "</body>")
        await sp.wait_for_timeout(140)
        sraw = await sp.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        sid = await sp.evaluate("""() => ({amz: amz.getAttribute('mmid'), jp: jp.getAttribute('mmid'),
            txt: txt.getAttribute('mmid'), real: real.getAttribute('mmid')})""")
        sby = {str(e.get("mmid")): e for e in sraw}
        for key, want, why in (
            ("amz", True, "a value='-1' sentinel prompt is unselected"),
            ("jp", True, "...in Japanese too, with no vocabulary involved"),
            ("txt", True, "...and a prompt whose value IS its own text"),
            ("real", False, "...while a real pre-selected first option is NOT flagged"),
        ):
            e = sby.get(str(sid.get(key))) or {}
            check(f"W13-{key} {why}", bool(e.get("unselected")) == want,
                  f"unselected={e.get('unselected')} value={e.get('value')!r}")
        await sp.close()

        # ---- W14: content that was invisible even to the DIAGNOSTIC ---------
        # Three drop paths were bare `return`s: they removed elements without
        # calling _drop, so `read_page(ledger=true)` — the tool whose entire job is
        # answering "why is this element missing?" — could not see them either.
        # Proven by a static audit with fixtures; these pin the fixes.
        gp = await browser.new_page(viewport={"width": 1200, "height": 800})
        await gp.set_content(
            "<!DOCTYPE html><meta charset=utf-8><body style='margin:0'>"
            # a media player's PRIMARY control, unlabelled and thin
            "<div role=slider tabindex=0 aria-valuenow=30"
            " style='width:600px;height:8px;background:#ccc'></div>"
            # an accordion expander bar: a real <button>, 400x12
            "<button style='width:400px;height:12px'><svg width=8 height=8></svg></button>"
            # ...but a labelless 10x200 anchor IS decoration (a splitter/rail)
            "<a href=# style='display:block;width:10px;height:200px'></a>"
            # [inert] is the W3C 'cannot be interacted with'; its counter existed
            # and could never increment, so this presented as fully clickable
            "<div inert><button>Wizard step 2</button></div>"
            "<button>Play</button></body>")
        await gp.wait_for_timeout(140)
        gl = await gp.evaluate("(function(){ " + COLLECT
                               + "; return _collectInteractivePage(true, null, 'compact', true); })()")
        _kept = [(e.get("tag"), e.get("role")) for e in (gl.get("elements") or [])]
        _rules = gl.get("byRule") or {}
        check("W14 an unlabelled role=slider seek bar is a control, not a sliver",
              ("div", "slider") in _kept, f"kept={_kept}")
        check("W14b ...and a thin real <button> expander is too",
              sum(1 for t, _ in _kept if t == "button") == 2, f"kept={_kept}")
        # W14c ASSERTED THE OLD POLICY. A labelless 10x200 anchor is still judged
        # decoration — but that judgement is an aspect ratio, so it now sets
        # PROMINENCE, not existence: the row is kept, addressable, and folded into
        # the PROBABLY DECORATION line. A heuristic whose accuracy on an unseen site
        # is unknowable must never decide whether an element exists for the agent.
        _spl = next((e for e in (gl.get("elements") or [])
                     if e.get("tag") == "a" and (e.get("w") or 0) <= 12), None)
        check("W14c a labelless 10x200 <a> is DEMOTED, not deleted",
              bool(_spl) and str(_spl.get("demoted") or "").startswith("was:"),
              f"demoted={(_spl or {}).get('demoted')!r} byRule={_rules}")
        check("W14d an [inert] region's controls are dropped and COUNTED",
              _rules.get("inert") == 1, f"byRule={_rules}")
        await gp.close()

        # ---- W15: a DISABLED control still exists ------------------------------
        # The most-reported false negative in the project: ~6 live agents across two
        # fan-outs found demoqa's City field absent from the listing, from find, and
        # from the decoration tier, because a react-select disabled until State is
        # chosen is a pointer-events:none wrapper around a disabled 4px input, and
        # `isInteractive` asks "can this be operated" -- the wrong question for
        # existence. The consequence is the dangerous kind: "this form has no City
        # field" and "the City field unlocks once you pick a State" were the same
        # output, which is also what let find answer a city query with the State field.
        dp = await browser.new_page(viewport={"width": 900, "height": 700})
        await dp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await dp.goto("about:blank")
        await dp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'><form>"
            "<label>State</label>"
            "<div style='width:419px;height:38px'><div>Select State</div>"
            "<input id=st style='width:4px;height:24px'></div>"
            "<label>City</label>"
            "<div id=cw style='width:419px;height:38px;pointer-events:none'><div>Select City</div>"
            "<input id=cty disabled style='width:4px;height:24px'></div>"
            "<button type=submit>Submit</button></form></body>")
        await dp.wait_for_timeout(150)
        _st = await dp.evaluate("(function(){ " + COLLECT
                                + "; return _collectInteractivePage(true,null,'compact',false,false); })()")
        _lst = await dp.evaluate("(function(){ " + COLLECT
                                 + "; return _collectInteractivePage(false,null,'compact',false,false); })()")
        _cty = await dp.evaluate(
            "()=>document.getElementById('cty').getAttribute('mmid')")
        _e = next((e for e in _st if str(e.get("mmid")) == str(_cty)), None)
        check("W15 a disabled form control is COLLECTED, not deleted",
              _e is not None, f"city input mmid={_cty} present={_e is not None}")
        check("W15b ...flagged (disabled), so 'absent' and 'switched off' differ",
              bool(_e) and _e.get("disabled") is True
              and any("Select City" in l and "(disabled)" in l for l in _lst.splitlines()),
              next((l.strip() for l in _lst.splitlines() if "Select City" in l), "NOT IN LISTING"))
        # The rescue must not turn containers into controls: an earlier version kept
        # anything CONTAINING a form control, so <html>/<body>/<form> and every
        # wrapper became clickable targets and actions resolved to them.
        _wrap = await dp.evaluate("()=>document.getElementById('cw').getAttribute('mmid')")
        _forms = [e for e in _st if e.get("tag") in ("html", "body", "form")]
        check("W15c ...and no container was promoted to a control",
              not _forms and not any(str(e.get("mmid")) == str(_wrap) and not e.get("demoted")
                                     for e in _st),
              f"containers listed={[e.get('tag') for e in _forms]}")
        # W15d: `(disabled)` MEANS THE PAGE SAID DISABLED. The State side of this
        # same fixture is the control: its wrapper has no pointer-events:none and its
        # input has no disabled attribute, so nothing about it may carry the flag.
        # The bug this pins inferred (disabled) from pointer-events:none, which
        # component libraries put on the REAL control while routing clicks through a
        # wrapping label. Two live agents proved it wrong by acting: Bootstrap's
        # checks-radios page flagged 18 `.btn-check` rows when only 4 carry the
        # attribute, and clicking one flipped its .checked false->true; on Vuetify the
        # flag landed on the children of a `(current)` link and a `(selected)` tab,
        # and on a ref that accepted a successful form_input seconds later. A wrong
        # (disabled) tells the agent NOT to act, and it also voids the marker where
        # it is right — W15b's City field uses the identical token.
        await dp.close()

        # REQUIRED SHAPE: pointer-events:none on the NATIVE CONTROL ITSELF, with a
        # <label for> routing the click — this is Bootstrap's `.btn-check`, which
        # clips the input to rect(0,0,0,0) and styles the label as the button. Do NOT
        # "simplify" this by moving pointer-events onto a wrapper div: the first
        # version of this fixture did that and passed pre-fix, because the wrapper
        # never carried the flag. The real defect only appears when the control the
        # agent must act on is the one with pointer-events:none.
        bp = await browser.new_page(viewport={"width": 900, "height": 700})
        await bp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await bp.goto("about:blank")
        await bp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<input type=checkbox id=live style='pointer-events:none;width:16px;height:16px'>"
            "<label for=live style='display:inline-block;width:120px;height:30px'>Bold</label>"
            "<input type=checkbox id=dead disabled style='width:16px;height:16px'>"
            "<label for=dead style='display:inline-block;width:120px;height:30px'>Locked</label>"
            "</body>")
        await bp.wait_for_timeout(150)
        _bst = await bp.evaluate("(function(){ " + COLLECT
                                 + "; return _collectInteractivePage(true,null,'compact',false,false); })()")
        _mm = await bp.evaluate("()=>({live:document.getElementById('live').getAttribute('mmid'),"
                                "dead:document.getElementById('dead').getAttribute('mmid')})")
        _lv = next((e for e in _bst if str(e.get("mmid")) == str(_mm["live"])), None)
        _dd = next((e for e in _bst if str(e.get("mmid")) == str(_mm["dead"])), None)
        check("W15d (disabled) is NEVER inferred from pointer-events:none — a"
              " Bootstrap .btn-check style control is operable and must not be flagged",
              _lv is not None and _lv.get("disabled") is not True,
              f"present={_lv is not None} disabled={(_lv or {}).get('disabled')} "
              f"(clicking one of these live flipped .checked false->true)")
        check("W15e ...and the DECLARED disabled twin beside it still is flagged,"
              " so the marker keeps its meaning",
              _dd is not None and _dd.get("disabled") is True,
              f"present={_dd is not None} disabled={(_dd or {}).get('disabled')}")
        await bp.close()

        # ---- W18: value= belongs to the FIELD, not to its neighbours ----------
        # The input-combobox hoist reads the displayed selection off a sibling node,
        # which is right for Ant/select2/Chosen and was unbounded in three ways:
        #  - a DECLARED LIVE REGION counted as contents. Stack Overflow's search
        #    reported value="Loading…" while the field was empty. A node marked
        #    aria-live / role=status / role=alert / <output> has SAID it is transient
        #    announcement text, so no vocabulary is needed to exclude it.
        #  - HELP AND ERROR TEXT was excluded by matching the English substrings
        #    "helper" and "error" against author-chosen class names, so a German
        #    "fehlertext" matched nothing and the prose landed in value=. HTML
        #    already carries the association: aria-describedby / aria-errormessage.
        #  - the WALK HAD NO BOUNDARY. Two hops reach <body> on a shallow page, so
        #    the whole page's text could become a field's value; only a
        #    `length <= 60` test stood in the way, and it held merely because most
        #    pages have more than 60 characters in them.
        vp = await browser.new_page(viewport={"width": 900, "height": 700})
        await vp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await vp.goto("about:blank")
        await vp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<div style='width:300px'><input id=so role=combobox aria-label=Search"
            " style='width:280px;height:28px'>"
            "<div role=status aria-live=polite style='width:280px;height:18px'>Loading&hellip;</div></div>"
            "<div style='width:300px'><input id=de role=combobox aria-label=Genre"
            " aria-describedby=hilfe style='width:280px;height:28px'>"
            "<div id=hilfe style='width:280px;height:18px'>W&auml;hlen Sie einen Titel</div></div>"
            "<div style='width:300px'><input id=ok role=combobox aria-label=City"
            " style='width:280px;height:28px'>"
            "<span style='display:inline-block;width:120px;height:18px'>Reykjav&iacute;k</span></div>"
            "</body>")
        await vp.wait_for_timeout(160)
        _vst = await vp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        _vm = await vp.evaluate(
            "()=>['so','de','ok'].map(i=>document.getElementById(i).getAttribute('mmid'))")

        def _val(i):
            e = next((x for x in _vst if str(x.get("mmid")) == str(i)), None)
            return (e or {}).get("value") or ""

        check("W18 a declared live region is never a field's value",
              _val(_vm[0]) == "", f"value={_val(_vm[0])!r} (was 'Loading…')")
        check("W18b help text is excluded by aria-describedby, not by an English"
              " class-name substring",
              _val(_vm[1]) == "", f"value={_val(_vm[1])!r}")
        check("W18c ...while a real hoisted selection still comes through",
              _val(_vm[2]) == "Reykjavík", f"value={_val(_vm[2])!r}")
        await vp.close()

        # ---- W17: rc-select / Ant Design -- a DECOY declared listbox ----------
        # The worst dropdown failure on record (CLAUDE.md #25): the picker found
        # zero options and then offered the site's own NAV BAR as the field's
        # options. Two causes, both here:
        #   (a) the trigger's aria-controls points at a HIDDEN listbox while the
        #       real, role-less rows are painted in a separate portal. Honouring a
        #       declaration that names something the user cannot see found nothing.
        #   (b) with no scope, the role scan ran DOCUMENT-WIDE, and anything on the
        #       page carrying [aria-selected] or li[data-value] qualified -- here,
        #       three nav items.
        # The portal carries none of the three popover-library attribute names the
        # candidate list used to be built from, which is why a framework-name list
        # could never have reached it. rc-select powers antd, so this is a
        # framework FAMILY, not one site.
        ap = await browser.new_page(viewport={"width": 900, "height": 700})
        await ap.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await ap.goto("about:blank")
        await ap.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<nav><div aria-selected=true style='width:80px;height:24px;cursor:pointer'>Products</div>"
            "<div aria-selected=false style='width:80px;height:24px;cursor:pointer'>Pricing</div>"
            "<div aria-selected=false style='width:80px;height:24px;cursor:pointer'>Docs</div></nav>"
            "<div id=trig role=combobox aria-controls=decoy aria-expanded=true tabindex=0"
            " style='width:200px;height:32px;border:1px solid #999'>Select a size</div>"
            "<div id=decoy role=listbox aria-hidden=true style='display:none'></div>"
            "<div id=portal style='position:absolute;top:40px;left:0;width:200px;z-index:1050'><div>"
            "<div style='width:200px;height:26px;cursor:pointer'>Small</div>"
            "<div style='width:200px;height:26px;cursor:pointer'>Medium</div>"
            "<div style='width:200px;height:26px;cursor:pointer'>Large</div>"
            "</div></div></body>")
        await ap.wait_for_timeout(160)
        _ar = await ap.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage('Medium', '#trig'); })()")
        check("W17 a hidden declared listbox is a DECOY; the visible portal is the popup",
              bool(_ar.get("ok")) and _ar.get("actual") == "Medium",
              f"ok={_ar.get('ok')} actual={_ar.get('actual')!r} scope={_ar.get('dbg', {}).get('scope')!r}")
        check("W17b ...and the page's nav is never offered as the field's options",
              not any(w in (_ar.get("msg") or "") for w in ("Products", "Pricing", "Docs")),
              f"msg={(_ar.get('msg') or '')[:110]!r}")
        # W17c IS THE LIVE ANTD CASE, AND W17/W17b DO NOT COVER IT. There the portal
        # is POPULATED, so the harvest finds real rows and wins before the widened
        # document scan can do damage. On ant.design 6.6.1 the field's list had not
        # rendered at all (find() confirmed no Jack/Lucy/Tom anywhere), so the
        # harvest found nothing, the document-wide fallback stood, and the site
        # header's items were handed back as the field's options with
        # "Pass one of these exactly" — an instruction that navigates off the page.
        # Emptying the portal is the whole point of this fixture: with rows in it the
        # check passes for the wrong reason, which is what W17 had been doing.
        await ap.evaluate("()=>{document.getElementById('portal').innerHTML='';}")
        await ap.wait_for_timeout(60)
        _ae = await ap.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage('Medium', '#trig'); })()")
        # OR1-OR3 — A LENGTH IS NOT A ROW TEST. The harvest rejected any candidate
        # whose text ran past 80 UTF-16 units, which is a chosen number deciding
        # whether an option can be PICKED AT ALL. Reproduced before fixing: a
        # 41-unit row picks and a 96-unit row comes back `no option matched
        # "<the text of the option that is right there>"` — a message that is
        # false about the page. It bites long labels (a delivery address, a legal
        # clause) and agglutinative languages hardest.
        # The question the number proxied for is "row or CONTAINER", because a
        # container's innerText is its rows concatenated and is therefore long.
        # That is decidable without a number: a candidate CONTAINING another
        # candidate is a container.
        _LONG = ("Standard delivery to a residential address in the contiguous "
                 "United States, 5 to 7 business days")
        assert len(_LONG) > 80, "the fixture must exceed the OLD cutoff or it proves nothing"
        await ap.goto("about:blank")
        await ap.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<div id=trig2 role=combobox aria-expanded=true tabindex=0"
            " style='width:400px;height:32px;border:1px solid #999'>Choose</div>"
            "<div id=portal2 style='position:absolute;top:40px;left:0;width:400px;"
            "z-index:1050'><div>"
            "<div style='width:400px;height:26px;cursor:pointer'>Pickup in store</div>"
            "<div style='width:400px;height:26px;cursor:pointer'>Express</div>"
            f"<div style='width:400px;height:26px;cursor:pointer'>{_LONG}</div>"
            "</div></div></body>")
        await ap.wait_for_timeout(140)
        _lr = await ap.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage(" + repr(_LONG) + ", '#trig2'); })()")
        check("OR1 an option whose label runs past the old 80-unit cutoff can be "
              "picked — a length was deciding whether an option EXISTS",
              # `actual` is a BOUNDED echo of the chosen row (#24 keeps a
              # generous marked bound on unbounded content), so the invariant is
              # that the pick SUCCEEDED and the echo is that option's own text,
              # not that the echo is the whole string.
              bool(_lr.get("ok"))
              and _LONG.startswith(str(_lr.get("actual") or "").split("\u2026")[0]),
              f"ok={_lr.get('ok')} actual={str(_lr.get('actual'))[:40]!r}")
        _sr = await ap.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage('Pickup in store', '#trig2'); })()")
        check("OR2 CONTROL: a short sibling in the same list still picks, so this "
              "did not simply widen the harvest into matching anything",
              bool(_sr.get("ok")) and _sr.get("actual") == "Pickup in store",
              f"ok={_sr.get('ok')} actual={str(_sr.get('actual'))[:40]!r}")
        # OR3 — THE CONTROL FOR THE RULE THAT REPLACED THE NUMBER. The wrapper
        # <div> holding both rows has the longest text on the page and is itself a
        # candidate; it must not be offered as an option. Without this, deleting
        # the length test outright would pass OR1 and OR2 while making every
        # container pickable.
        _wrap = await ap.evaluate(
            r"()=>document.querySelector('#portal2 > div').innerText.replace(/\s+/g,' ').trim()")
        _cr = await ap.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage(" + repr(_wrap) + ", '#trig2'); })()")
        check("OR3 CONTROL: the wrapper CONTAINING the rows is not itself pickable "
              "— a candidate holding another candidate is a container, not a row",
              _cr.get("ok") is False,
              f"ok={_cr.get('ok')} wrapper={_wrap[:48]!r}")

        # OR4 — THE GATE DID NOT JUST HIDE ONE OPTION, IT COULD HIDE THE LIST.
        # Found by ablating OR2 and asking why a control failed: the harvest needs
        # at least TWO sibling candidates to call something an options list, so a
        # two-option dropdown with one long label dropped to one candidate and
        # came back with NO options at all. The long row is not the only casualty
        # of a length test; its neighbours are.
        await ap.goto("about:blank")
        await ap.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<div id=trig3 role=combobox aria-expanded=true tabindex=0"
            " style='width:400px;height:32px;border:1px solid #999'>Choose</div>"
            "<div id=portal3 style='position:absolute;top:40px;left:0;width:400px;"
            "z-index:1050'><div>"
            "<div style='width:400px;height:26px;cursor:pointer'>Pickup</div>"
            f"<div style='width:400px;height:26px;cursor:pointer'>{_LONG}</div>"
            "</div></div></body>")
        await ap.wait_for_timeout(140)
        _tr = await ap.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage('Pickup', '#trig3'); })()")
        check("OR4 a two-option list keeps BOTH options when one label is long — "
              "the old cutoff dropped it below the two-sibling minimum and the "
              "SHORT option became unpickable too",
              bool(_tr.get("ok")) and _tr.get("actual") == "Pickup",
              f"ok={_tr.get('ok')} actual={str(_tr.get('actual'))[:40]!r} "
              f"msg={str(_tr.get('msg'))[:60]!r}")

        check("W17c when the real list has NOT rendered, the answer is 'no options',"
              " never the page's own navigation",
              _ae.get("ok") is False
              and not any(w in (_ae.get("msg") or "") for w in ("Products", "Pricing", "Docs")),
              f"ok={_ae.get('ok')} msg={(_ae.get('msg') or '')[:130]!r}")
        await ap.close()

        # ---- W20: A DECLARED STATE CHANGE IS AN EFFECT ----------------------
        # The click op decided "did anything happen?" from {url, element count, text
        # length}, all blind to a control whose entire job is to flip a state flag.
        # That was not merely a missed report, it was a DESTRUCTIVE DOUBLE ACTION: no
        # detectable effect auto-escalates to a trusted retry, so the second click
        # undid the first and the op then reported failure — an odd number of
        # attempts works, an even number does not, indistinguishably. Demonstrated
        # before the fix on both shapes, fingerprint byte-identical either side of a
        # click that plainly worked.
        # The negative control is the point: a genuinely inert button must still read
        # as no-effect, or the escalation that exists for Radix/HeadlessUI triggers
        # (fix #1) stops firing where it is needed.
        cp = await browser.new_page(viewport={"width": 800, "height": 600})
        await cp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await cp.goto("about:blank")
        await cp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<label><input type=checkbox id=cb style='width:16px;height:16px'> Email me</label>"
            "<button id=tg aria-pressed=false style='width:120px;height:28px'>Mute</button>"
            "<button id=inert style='width:120px;height:28px'>Does nothing</button>"
            # W20d/W20e: the two SAME-DOCUMENT widgets. Both are shaped so the
            # other three signals are blind by construction -- the sort REORDERS
            # rows (count unchanged, and `txt` is innerText's LENGTH, which a
            # permutation leaves identical) and the slider changes no text at
            # all. Only the element's own declared ARIA state moves.
            "<table><thead><tr><th id=amt aria-sort=none"
            " style='width:80px;height:20px'>Amount</th></tr></thead>"
            "<tbody id=tb><tr><td>30</td></tr><tr><td>10</td></tr>"
            "<tr><td>20</td></tr></tbody></table>"
            "<div id=sld role=slider aria-valuenow=20 aria-valuemin=0"
            " aria-valuemax=100 tabindex=0 style='width:120px;height:20px'></div>"
            # W20f's shape: the label is mmid 6, its control is hidden.
            "<label id=star for=rr style='width:20px;height:20px;"
            "display:inline-block'>&#9733;</label>"
            "<input id=rr type=radio name=rate value=1 style='position:absolute;"
            "width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)'>"
            "<script>document.getElementById('tg').addEventListener('click',function(){"
            "const p=this.getAttribute('aria-pressed')==='true';"
            "this.setAttribute('aria-pressed',p?'false':'true');});"
            "document.getElementById('amt').addEventListener('click',function(){"
            "this.setAttribute('aria-sort','ascending');"
            "var tb=document.getElementById('tb');"
            "var rs=[].slice.call(tb.rows);"
            "rs.sort(function(a,b){return (+a.cells[0].textContent)-(+b.cells[0].textContent);});"
            "rs.forEach(function(r){tb.appendChild(r);});});"
            "document.getElementById('sld').addEventListener('click',function(){"
            "this.setAttribute('aria-valuenow','40');});</script></body>")
        await cp.wait_for_timeout(130)
        # The sort header and the slider are neither <input> nor <button>, so a
        # selector naming those two tags gave them no mmid and `_clickEffectPage`
        # found no element -- which reads as `st: ''` on BOTH sides, i.e. exactly
        # like a click with no effect. A check that fails because its fixture
        # never reached the code is the vacuous-fixture problem pointing the
        # other way, and it is why W20d/W20e were written against a real DOM.
        await cp.evaluate("()=>{document.querySelectorAll("
                         "'input,button,th[aria-sort],[role=slider],label[for]')"
                         ".forEach((e,i)=>e.setAttribute('mmid',String(i+1)));}")

        async def _eff(sel):
            fb = await cp.evaluate("(function(){ " + EFFECT
                                   + "; return _clickEffectPage(\"" + sel + "\"); })()")
            await cp.evaluate("(function(){ " + CLICKP
                              + "; return _clickPage(\"" + sel + "\"); })()")
            await cp.wait_for_timeout(140)
            fa = await cp.evaluate("(function(){ " + EFFECT
                                   + "; return _clickEffectPage(\"" + sel + "\"); })()")
            return fb, fa, (fa.get("st") or "") != (fb.get("st") or "")

        _b1, _a1, _c1 = await _eff("[mmid='1']")
        check("W20 a checkbox click registers as an effect, so it is not clicked twice",
              _c1, f"st {_b1.get('st')!r} -> {_a1.get('st')!r}")
        _b2, _a2, _c2 = await _eff("[mmid='2']")
        check("W20b ...and so does an aria-pressed toggle",
              _c2, f"st {_b2.get('st')!r} -> {_a2.get('st')!r}")
        _b3, _a3, _c3 = await _eff("[mmid='3']")
        check("W20c ...while a genuinely inert button still reads as NO effect,"
              " so trusted escalation keeps working where fix #1 needs it",
              not _c3, f"st {_b3.get('st')!r} -> {_a3.get('st')!r}")
        # W20d: found by a live agent on ComponentBench. It clicked antd's
        # Amount header, the table sorted, the benchmark's own oracle fired --
        # and the guard said "the click was delivered and the page did not
        # react" in the same output as the completion banner. A false NO EFFECT
        # invites a retry, and a second click on a sort toggle cycles ascending
        # -> descending and UNDOES a correct answer.
        _b4, _a4, _c4 = await _eff("[mmid='4']")
        check("W20d a sort toggle's aria-sort registers as an effect, where the"
              " count and the text length are identical after a REORDER",
              _c4, f"st {_b4.get('st')!r} -> {_a4.get('st')!r}")
        _b5, _a5, _c5 = await _eff("[mmid='5']")
        check("W20e ...and so does a slider's aria-valuenow, which changes no"
              " text anywhere on the page",
              _c5, f"st {_b5.get('st')!r} -> {_a5.get('st')!r}")
        # W20f: MUI's Rating. Clicking a half-star <label> sets the rating, and
        # the state moves to a visuallyHidden <input type=radio> SIBLING -- so
        # nothing textual changes, the label's own attributes do not move, and
        # the guard said NO EFFECT on a click that had worked. A false NO EFFECT
        # tells an agent to disbelieve a correct action, which is the expensive
        # direction. `HTMLLabelElement.control` is HTML's own association, `for=`
        # or wrapping, resolved by the spec rather than by walking siblings.
        _b6, _a6, _c6 = await _eff("[mmid='6']")
        check("W20f a <label> whose state lives on the control it is declared"
              " for registers as an effect",
              _c6, f"st {_b6.get('st')!r} -> {_a6.get('st')!r}")
        await cp.close()

        # ---- W19: `near=` must be text a HUMAN CAN SEE -----------------------
        # The legend calls it "nearest visible text", and the sibling walk read
        # things nobody can see. `.textContent` on a COMMENT node returns the comment
        # body — unlike element.textContent, which excludes comment descendants — and
        # an element sibling's textContent includes display:none text. Found by an
        # independent audit, demonstrated live end to end: with
        # `<!-- promo code discount coupon --><input>`, find("promo code coupon
        # field") returned that input under `Found 1 element(s) matching`, so an
        # agent would type a promo code into a field whose only match is a
        # developer's comment. `near=` counts as CONTENT coverage in find's scorer,
        # which is what carries an invisible string into the confident results.
        np = await browser.new_page(viewport={"width": 900, "height": 700})
        await np.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await np.goto("about:blank")
        await np.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<div><!-- promo code discount coupon -->"
            "<input id=nc style='width:200px;height:24px'></div>"
            "<div><span style='display:none'>HIDDEN_LABEL_QRS</span>"
            "<input id=nh style='width:200px;height:24px'></div>"
            "<div>Visible Label<input id=nv style='width:200px;height:24px'></div>"
            # THE ZERO-AREA HOLE. checkVisibility() returns TRUE for a 0x0 box, so
            # this shape passed every filter and landed in near=. An audit injected
            # exactly it and then steered find() with the injected words under a
            # confident header — attacker-controlled text choosing the agent's target.
            "<div><span style='display:inline-block;width:0;height:0;overflow:hidden'>"
            "NIMBUS_DOCKET_ZZZ</span>"
            "<input id=nz style='width:200px;height:24px'></div>"
            "</body>")
        await np.wait_for_timeout(150)
        _nst = await np.evaluate("(function(){ " + COLLECT
                                 + "; return _collectInteractivePage(true); })()")
        _nm = await np.evaluate(
            "()=>({c:document.getElementById('nc').getAttribute('mmid'),"
            "h:document.getElementById('nh').getAttribute('mmid'),"
            "z:document.getElementById('nz').getAttribute('mmid'),"
            "v:document.getElementById('nv').getAttribute('mmid')})")

        def _near(key):
            e = next((x for x in _nst if str(x.get("mmid")) == str(_nm[key])), None)
            return (e or {}).get("near") or ""

        check("W19 near= does not report an HTML COMMENT as visible text",
              "promo" not in _near("c").lower(), f"near={_near('c')!r}")
        check("W19b ...nor display:none text",
              "HIDDEN_LABEL_QRS" not in _near("h"), f"near={_near('h')!r}")
        check("W19c ...nor ZERO-AREA text — checkVisibility() returns true for a 0x0"
              " box, which is the shape an audit used to steer find()",
              "NIMBUS_DOCKET_ZZZ" not in _near("z"), f"near={_near('z')!r}")
        check("W19d ...while a genuinely visible preceding label still works"
              " (the over-correction guard)",
              _near("v") == "Visible Label", f"near={_near('v')!r}")
        await np.close()

        # ---- W17d: A COMBOBOX'S OPTIONS ARE NEVER `menuitem` ------------------
        # ant.design's docs site, measured live: the picker for "Select a person"
        # offered "Components Overview", "Changelog v6.6.1", "Button", "FloatButton",
        # "Icon", "Typography", "Divider", "Flex" -- the SITE'S LEFT SIDEBAR, zero of
        # them the field's options -- under "Pass one of these exactly", an
        # instruction that navigates the agent off the page.
        #
        # THE SIDEBAR MUST BE INSIDE <main>, WITH NO LANDMARK ANYWHERE ON ITS CHAIN.
        # That is the real shape, and it is what defeated the previous guard: a list
        # of landmark elements and roles (nav/header/footer/aside + navigation/
        # menubar/banner/contentinfo). antd's chain is
        #     li[role=menuitem] -> ul[role=menu] -> div -> main -> body
        # so wrapping this fixture's menu in a <nav> would make it pass against the
        # old guard too, and prove nothing. The rule now used is a spec relationship:
        # ARIA's combobox pattern opens a listbox/tree/grid/dialog, never a menu, so a
        # menuitem is categorically not one of a combobox's values.
        mp = await browser.new_page(viewport={"width": 1000, "height": 800})
        await mp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await mp.goto("about:blank")
        await mp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'><main>"
            "<ul role=menu style='position:sticky;z-index:1'>"
            + "".join(f"<li role=menuitem style='width:180px;height:24px;cursor:pointer'>"
                      f"Sidebar item {i}</li>" for i in range(6))
            + "</ul>"
            "<div id=ctl role=combobox aria-expanded=true tabindex=0"
            " style='width:200px;height:32px;border:1px solid #999'>Select a person</div>"
            "</main></body>")
        await mp.wait_for_timeout(150)
        _mr = await mp.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage('Beatrice', '#ctl'); })()")
        check("W17d a combobox is never offered `menuitem`s as its options, even when"
              " no landmark appears anywhere on their ancestor chain",
              _mr.get("ok") is False
              and not any(w in (_mr.get("msg") or "") for w in ("Sidebar item", "Sidebar")),
              f"ok={_mr.get('ok')} msg={(_mr.get('msg') or '')[:120]!r}")
        # And the converse: a menu-backed dropdown (Radix DropdownMenu style) declares
        # aria-haspopup="menu" on a button, and its menuitems ARE its options.
        await mp.evaluate("()=>{const c=document.getElementById('ctl');"
                         "c.setAttribute('role','button');"
                         "c.setAttribute('aria-haspopup','menu');}")
        _mr2 = await mp.evaluate(
            "(function(){ " + PICK + "; return _pickOptionPage('Sidebar item 3', '#ctl'); })()")
        check("W17e ...while a trigger declaring aria-haspopup=menu still picks a"
              " menuitem (the guard is a role relationship, not a ban)",
              _mr2.get("ok") is True and "Sidebar item 3" in str(_mr2.get("actual") or ""),
              f"ok={_mr2.get('ok')} actual={_mr2.get('actual')!r}")
        await mp.close()

        # ---- W17f: THE WRITE PATH MUST NOT BE NARROWER THAN THE COLLECTOR ----
        # Found LIVE, not by a fixture. The fixture app's region picker is the
        # rc-select shape with NO role and NO aria-haspopup -- just
        # `<button data-combo-trigger aria-expanded aria-controls=decoy>` -- and
        # W17 above models the EASIER variant that declares role=combobox, so
        # nothing here covered it. The COLLECTOR already calls it a popup trigger
        # (its `hasPopup` returns true for aria-expanded + aria-controls, and the
        # listing prints "(opens menu/popup)"), while BOTH write-path classifiers
        # stopped at aria-haspopup and fell through to TEXT.
        #
        # Measured on the running app, same element, same value:
        #     form_input  -> NOT DONE: ... it is a <button>, nothing was written
        #     fill_form   -> ok:true, actual:"eu-west-1", msg:"typed"
        # and the hidden input carrying the value stayed "". fill_form is the tool
        # the docs call "strongly preferred" for multi-field forms, so the whole
        # field was silently dropped under a success sentence -- and a recorded
        # flow would have baked that in as a passing step.
        kp = await browser.new_page(viewport={"width": 900, "height": 700})
        await kp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await kp.goto("about:blank")
        await kp.set_content(
            "<!doctype html><meta charset=utf-8><body>"
            "<button id=trig type=button data-combo-trigger aria-expanded=false"
            " aria-controls=decoy aria-label='Region'><span>Select a region</span></button>"
            "<ul id=decoy role=listbox hidden style='display:none'></ul>"
            "<button id=plain>Save</button>"
            "<input id=txt type=text>"
            "<div id=disc aria-expanded=false aria-controls=panel>More</div>"
            "<div id=panel hidden></div>"
            "</body>")
        await kp.wait_for_timeout(120)
        FK = extract("_fieldKindPage")
        async def _kind(sel):
            return await kp.evaluate("(function(){ " + FK + "; return _fieldKindPage(" + repr(sel) + "); })()")
        _k_trig = await _kind("#trig")
        check("W17f a role-less, haspopup-less aria-expanded+aria-controls trigger "
              "is a COMBOBOX to the write path, as it already is to the collector",
              bool((_k_trig or {}).get("is_combobox")),
              f"{_k_trig}")
        _k_txt = await _kind("#txt")
        check("W17f2 CONTROL: a real text input is NOT reclassified",
              not (_k_txt or {}).get("is_combobox") and not (_k_txt or {}).get("is_native_select"),
              f"{_k_txt}")
        _k_plain = await _kind("#plain")
        check("W17f3 CONTROL: a plain button declaring nothing is not a combobox "
              "either — the rule is the declaration, not the tag",
              not (_k_plain or {}).get("is_combobox"),
              f"{_k_plain}")
        await kp.close()

        # ---- W17g: THE HARVEST SCRAPED THE DIALOG THAT HOLDS THE TRIGGER ----
        # The harvest fallback's container list contains [role="dialog"], and a
        # combobox inside a form dialog is the commonest layout there is -- it is
        # the shape #97 was found on. _pickOptionPage already rejects a container
        # that CONTAINS the trigger in two places (the aria-controls scope, and the
        # structural candidate pool), and the harvest had neither rule, so whenever
        # the popover was not open it scraped the enclosing modal.
        #
        # Measured on the running fixture app (127.0.0.1:8787, logged in, modal
        # opened the way a user opens it), calling the shipped _pickOptionPage with
        # the popover shut:
        #     Visible options are: "Select a region", "⌄"      <- the TRIGGER'S SPANS
        # and with a one-child trigger, the biggest sibling group in the dialog is
        # its footer:
        #     Visible options are: "Cancel", "Create project"
        # both under "Pass one of these exactly" -- an instruction that discards the
        # form. That is #25's worst dropdown failure ("offered the site's own nav
        # bar as the field's options") landing on a DESTRUCTIVE control.
        #
        # Three clauses, each already stated elsewhere in the codebase, and each
        # measured to earn its place:
        #  (1) the trigger's own DECLARED state gates the harvest -- the rule
        #      _countVisibleOptionsPage already applies. Scoped to the harvest, so
        #      a widget whose aria-expanded lies still picks real role=option rows
        #      (W17g5).
        #  (2) a row inside the trigger is never one of its options -- without it,
        #      asking for the label the trigger is SHOWING matched the trigger's own
        #      span, clicked it and returned ok:true (W17g3).
        #  (3) rows scraped from a container that contains the trigger may still be
        #      CLICKED when one matches, but are never ENUMERATED as "the options".
        #      Rejecting the container outright was measured as a regression on two
        #      reachable shapes (W17g6), and clauses 2+3 WITHOUT clause 1 introduced
        #      a NEW silent wrong success -- clicking a foreign "recently used" chip
        #      elsewhere in the dialog (W17g7).
        gp = await browser.new_page(viewport={"width": 900, "height": 700})
        await gp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))

        def _dlg(trig_attrs, spans, pop_attrs, pop_style="position:absolute;z-index:40",
                 extra=""):
            sp = "".join(f"<span>{s}</span>" for s in spans)
            return ("<!doctype html><meta charset=utf-8><body style='margin:0'>"
                    "<div role=dialog style='position:fixed;inset:0;background:#fff'>"
                    "<h2>New project</h2><div style='position:relative'>"
                    f"<button id=t data-combo-trigger {trig_attrs} style='cursor:pointer'>{sp}</button>"
                    "<ul id=decoy role=listbox hidden style='display:none'></ul>"
                    f"<div class=pop {pop_attrs} style='{pop_style}'>"
                    "<div style='cursor:pointer;width:120px;height:20px'>eu-west-1</div>"
                    "<div style='cursor:pointer;width:120px;height:20px'>us-east-1</div>"
                    f"</div></div>{extra}"
                    "<div><button style='cursor:pointer'>Cancel</button>"
                    "<button style='cursor:pointer'>Create project</button></div>"
                    "</div></body>")

        _EF = 'aria-expanded="false" aria-controls="decoy"'
        _ET = 'aria-expanded="true" aria-controls="decoy"'

        async def _gpick(html, want, setup=None):
            await gp.goto("about:blank")
            await gp.set_content(html)
            await gp.wait_for_timeout(110)
            if setup:
                await gp.evaluate(setup)
            return await gp.evaluate(
                "(function(){ " + PICK + "; return _pickOptionPage("
                + json.dumps(want) + ", '#t'); })()")

        _g1 = await _gpick(_dlg(_EF, ["Select a region"], "hidden"), "eu-west-1")
        _m1 = _g1.get("msg") or ""
        check("W17g a shut combobox never offers its enclosing dialog's own "
              "controls as the field's options",
              not _g1.get("ok")
              and not any(w in _m1 for w in ("Cancel", "Create project")),
              f"msg={_m1[:120]!r}")

        _g2 = await _gpick(_dlg(_EF, ["Select a region", "⌄"], "hidden"), "eu-west-1")
        _m2 = _g2.get("msg") or ""
        check("W17g2 ...nor the TRIGGER'S OWN label and chevron",
              not _g2.get("ok") and "Select a region" not in _m2 and "⌄" not in _m2,
              f"msg={_m2[:120]!r}")

        _g3 = await _gpick(_dlg(_EF, ["Select a region", "⌄"], "hidden"), "Select a region")
        check("W17g3 asking for the text the trigger is SHOWING is not reported as "
              "a pick — the trigger's own span is not one of its options",
              not _g3.get("ok"),
              f"ok={_g3.get('ok')} actual={_g3.get('actual')!r}")

        _chip = ("<p>Recently used:</p><div>"
                 "<span id=chip style='cursor:pointer;width:90px;height:20px;"
                 "display:inline-block'>eu-west-1</span>"
                 "<span style='cursor:pointer;width:90px;height:20px;"
                 "display:inline-block'>ap-south-1</span></div>")
        _g7 = await _gpick(_dlg(_EF, ["Select a region"], "hidden", extra=_chip), "eu-west-1",
                           setup="() => { window.__c = false; document.getElementById('chip')"
                                 ".addEventListener('click', () => { window.__c = true; }); }")
        _clicked = await gp.evaluate("() => window.__c")
        check("W17g4 a foreign element elsewhere in the dialog matching the "
              "requested text is never clicked while the widget declares itself "
              "closed — the declared state is what separates this from W17g6",
              not _clicked and not _g7.get("ok"),
              f"foreign chip clicked={_clicked} ok={_g7.get('ok')}")

        _g4 = await _gpick(_dlg(_ET, ["Select a region", "⌄"], ""), "eu-west-1")
        check("W17g5 CONTROL: the same widget OPEN still picks",
              bool(_g4.get("ok")) and _g4.get("actual") == "eu-west-1",
              f"ok={_g4.get('ok')} actual={_g4.get('actual')!r}")

        _g5 = await _gpick(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<div role=dialog style='position:fixed;inset:0;background:#fff'>"
            "<div style='position:relative'>"
            "<button id=t data-combo-trigger aria-expanded='false' aria-controls='lb'"
            " style='cursor:pointer'><span>Select a region</span></button>"
            "<ul id=lb role=listbox style='position:absolute;z-index:40'>"
            "<li role=option style='width:120px;height:20px'>eu-west-1</li>"
            "<li role=option style='width:120px;height:20px'>us-east-1</li>"
            "</ul></div></div></body>", "eu-west-1")
        check("W17g6 CONTROL: a trigger whose aria-expanded lies still picks when "
              "real role=option rows are visible — clause 1 gates the HARVEST, "
              "never the standard-ARIA path",
              bool(_g5.get("ok")) and _g5.get("actual") == "eu-west-1",
              f"ok={_g5.get('ok')} actual={_g5.get('actual')!r}")

        _g6 = await _gpick(_dlg("role=combobox " + _ET, ["Select a region"], "",
                                "position:static"), "eu-west-1")
        check("W17g7 CONTROL: an OPEN, role-less, NOT-stacked popover inside the "
              "dialog still picks — rejecting a trigger-containing container "
              "outright was measured as a regression on exactly this shape",
              bool(_g6.get("ok")) and _g6.get("actual") == "eu-west-1",
              f"ok={_g6.get('ok')} actual={_g6.get('actual')!r}")
        await gp.close()

        # ---- W16: which tab is selected, decided by DECLARATIONS -------------
        # `(current)/(selected)` tells the agent "already active; don't re-click",
        # so a wrong one suppresses a real action. It used to be answered, after
        # every ARIA signal, by an active|selected|current CLASS TOKEN — the only
        # wordlist left in the state path. ARIA's own tab pattern declares two
        # better signals and neither was used: the selected tab's aria-controls
        # panel is the rendered one, and the pattern specifies tabindex="0" on the
        # active tab with -1 on the others. None of the three tabsets below carries
        # aria-selected. The counter proves the fallback is reached ONLY by the
        # tabset that declares nothing — instrumentation, so the wordlist can be
        # deleted on evidence rather than on the argument.
        tp2 = await browser.new_page(viewport={"width": 900, "height": 700})
        await tp2.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await tp2.goto("about:blank")
        await tp2.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<div role=tablist><div role=tab aria-controls=pa style='width:90px;height:26px'>A-one</div>"
            "<div role=tab aria-controls=pb style='width:90px;height:26px'>A-two</div></div>"
            "<div id=pa style='width:200px;height:20px'>panel a</div>"
            "<div id=pb style='display:none'>panel b</div>"
            "<div role=tablist><div role=tab tabindex=0 style='width:90px;height:26px'>B-one</div>"
            "<div role=tab tabindex=-1 style='width:90px;height:26px'>B-two</div></div>"
            "<div role=tablist><div role=tab class='tab active' style='width:90px;height:26px'>C-one</div>"
            "<div role=tab class=tab style='width:90px;height:26px'>C-two</div></div></body>")
        await tp2.wait_for_timeout(150)
        _t = await tp2.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        _act = {}
        for e in _t:
            lab = (e.get("label") or e.get("name") or "").strip()
            if lab[:2] in ("A-", "B-", "C-"):
                _act[lab] = e.get("active") or ""
        check("W16 aria-controls panel visibility decides the selected tab",
              _act.get("A-one") == "selected" and _act.get("A-two") == "",
              f"A-one={_act.get('A-one')!r} A-two={_act.get('A-two')!r}")
        check("W16b roving tabindex (0 here, -1 on a sibling) decides it too",
              _act.get("B-one") == "selected" and _act.get("B-two") == "",
              f"B-one={_act.get('B-one')!r} B-two={_act.get('B-two')!r}")
        # W16c WAS the instrumentation gate and is now the DELETION gate, the same
        # role W1 took when #24 deleted the placeholder wordlist. The tabset "C"
        # declares nothing — no aria-selected, no aria-controls, no roving tabindex,
        # only `class="tab active"` — and the honest output is therefore NO state
        # marker at all. Measured before deleting: ablated across 99 live pages with
        # a per-page drift floor, the class token's total effect on the `active`
        # field was ZERO, on a corpus containing shadcn, chakra, antd, vuetify,
        # ng_material, bootstrap, headlessui, openui5 and react_aria — so the shape
        # is abundantly present and the two declared signals above were already
        # deciding every real case.
        # A class name is not a declaration: `active` is equally an animation state
        # or a "current-user" marker, and a WRONG (current) tells the agent not to
        # click the thing it needs — the failure class the fan-out measured directly
        # on `(disabled)`, where 18 Bootstrap rows were flagged inert and one was
        # clicked to prove otherwise.
        check("W16c a tabset that declares NOTHING gets no state marker — a class"
              " name is not a declaration",
              _act.get("C-one") == "" and _act.get("C-two") == "",
              f"C-one={_act.get('C-one')!r} C-two={_act.get('C-two')!r}"
              f" (both must be empty; the declared tabsets A and B are W16/W16b)")

        # W16d/W16e — A `data-*` ATTRIBUTE IS NOT A DECLARATION EITHER, and the
        # marker now says so. HTML defines data-* as "custom data private to the
        # page" with "no meaning to user agents", so reading `data-active="true"`
        # as selected state is reading something the spec gives no meaning. It is
        # KEPT rather than deleted (#23's precedent for `data-testid` as a name:
        # better than nothing where nothing else is declared) and ATTRIBUTED, so a
        # reader can discount it. A bare `(current)` cannot be discounted, and a
        # wrong one tells an agent not to click the thing it needs.
        await tp2.goto("about:blank")
        await tp2.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<button data-active=true style='width:90px;height:26px'>D-one</button>"
            "<button data-current=true style='width:90px;height:26px'>D-two</button>"
            "<div role=tab aria-selected=true style='width:90px;height:26px'>E-one</div>"
            "<button style='width:90px;height:26px'>D-plain</button></body>")
        await tp2.wait_for_timeout(120)
        _t2 = await tp2.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        _a2 = {}
        for e in _t2:
            lab = (e.get("label") or e.get("name") or "").strip()
            if lab[:2] in ("D-", "E-"):
                _a2[lab] = e.get("active") or ""
        check("W16d a state read off a data-* attribute NAMES its source, so the "
              "one notation that is a guess is distinguishable from the ones that "
              "are declarations",
              "from data-*" in _a2.get("D-one", "")
              and "from data-*" in _a2.get("D-two", "")
              and _a2.get("D-one", "").startswith("active")
              and _a2.get("D-two", "").startswith("current"),
              f"D-one={_a2.get('D-one')!r} D-two={_a2.get('D-two')!r}")
        check("W16e CONTROL: a DECLARED aria-selected still gets the bare marker, "
              "so the attribution marks the guess and not every state",
              _a2.get("E-one") == "selected" and _a2.get("D-plain") == "",
              f"E-one={_a2.get('E-one')!r} D-plain={_a2.get('D-plain')!r}")
        await tp2.close()

        # ---- W21: writing to something that cannot hold text ---------------------
        # `_enterTextPage` reported `Typed into ref_N` for any element it was handed,
        # and decided ok/failed by comparing the requested text against the element's
        # own inner text. On a non-field both halves are wrong: nothing is written,
        # and the readback check added in #23 — which exists to turn a false Success
        # into a failure — INVERTS into a false success whenever the element's own
        # label happens to contain the text. Live: form_input at a div reported
        # success for a write that never happened.
        #
        # THE DIV MUST CONTAIN THE TYPED STRING or this passes for the wrong reason:
        # the interesting case is not "we noticed it failed", it is "the readback
        # agreed with us".
        wp = await browser.new_page(viewport={"width": 800, "height": 600})
        await wp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE. add_init_script only affects documents
        # created AFTER it, and set_content reuses the existing about:blank — so
        # without this goto, listener_tag.js never runs and every fixture below is
        # testing an untagged page. Found while adding S14: the attachShadow wrap
        # read as broken when it was the harness that was. C13 now enforces it.
        await wp.goto("about:blank")
        await wp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<div id=d onclick='void 0' style='width:300px;height:30px'>Search products</div>"
            "<button id=b style='width:120px;height:30px'>Go</button>"
            "<input id=i style='width:200px;height:24px'>"
            "</body>")
        await wp.wait_for_timeout(100)

        async def _type(sel, txt):
            return await wp.evaluate("(function(){ " + TYPETEXT + "; return _enterTextPage("
                                     + json.dumps(sel) + "," + json.dumps(txt) + "); })()")

        _rd = await _type("#d", "Search")
        check("W21 writing to an element that cannot hold text is refused, not"
              " reported as typed",
              _rd.get("ok") is False and "Typed into" not in (_rd.get("msg") or ""),
              f"ok={_rd.get('ok')} msg={(_rd.get('msg') or '')[:110]!r}")
        _rb = await _type("#b", "Go")
        check("W21b ...including a <button>, whose value property makes it look"
              " writable while typing into it does nothing",
              _rb.get("ok") is False and "Typed into" not in (_rb.get("msg") or ""),
              f"ok={_rb.get('ok')} msg={(_rb.get('msg') or '')[:90]!r}")
        # The negative control. Without it, refusing EVERYTHING would pass both
        # checks above while breaking the only thing this function is for.
        _ri = await _type("#i", "hello")
        check("W21c ...and a real text input still accepts the write",
              _ri.get("ok") is True and _ri.get("actual") == "hello",
              f"ok={_ri.get('ok')} actual={_ri.get('actual')!r}")
        await wp.close()

        # ---- W22-W25: what the DOCUMENT declares about a field, adopted from
        # browser-use's serializer. Every assertion below is about an attribute the
        # page wrote; none of it is inferred, so this stays inside the rule #27/#28
        # set for the existence path.
        #
        # NOT VACUOUS — verified by running each against the pre-change collector:
        # W22/W22b/W22c and W23 report `constraints`/`options` as None (the fields
        # did not exist), and W24 finds the literal secret inside the listing JSON.
        # W22d and W23b are the negative controls: without them, emitting the block
        # unconditionally would pass every positive check while taxing every row on
        # every page, which is the cost that has to stay at zero for pages that
        # declare nothing.
        cp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await cp.set_content(
            "<form>"
            "<label for=zip>Postcode</label>"
            "<input id=zip name=ZIP pattern='[0-9]{5}' maxlength=5 inputmode=numeric required>"
            "<label for=dob>Date of birth</label>"
            "<input id=dob type=date min='2020-01-01' max='2030-12-31'>"
            "<label for=vol>Volume</label><input id=vol type=range min=0 max=11 step=1>"
            "<label for=pw>Password</label><input id=pw type=password value='hunter2-SECRET'>"
            "<label for=pw2>Confirm</label><input id=pw2 type=password>"
            "<label for=st>State</label>"
            "<select id=st><option>Alabama</option><option>Alaska</option><option>Arizona</option></select>"
            # W23d/W23e: the live shape -- a prompt option carrying BOTH `selected`
            # and `disabled`, so it is the load-time selection AND the one entry
            # that cannot be chosen. The <optgroup disabled> is the INHERITED case,
            # which `o.disabled` does not report and `:disabled` does.
            "<select id=pick aria-label='Pick one'>"
            "<option selected disabled>Please select an option</option>"
            "<option>Option 1</option>"
            "<optgroup disabled label='Later'><option>Option 2</option></optgroup>"
            "</select>"
            "<label for=plain>Nickname</label><input id=plain>"
            "</form>"
        )
        await cp.wait_for_timeout(120)
        craw = await cp.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        crow = await cp.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()")
        cjson = json.dumps(craw, default=str)

        def one(el_id):
            for e in craw:
                if (e.get("id") or "") == el_id or el_id in json.dumps(e, default=str):
                    return e
            return {}

        _zip = next((e for e in craw if (e.get("name") or "") == "Postcode"), {})
        check("W22 a pattern-guarded field publishes what it ACCEPTS"
              " (pattern/maxlength/inputmode), not just (required)",
              all(t in (_zip.get("constraints") or "")
                  for t in ("pattern=", "[0-9]{5}", "maxlength=5", "inputmode=numeric")),
              f"constraints={_zip.get('constraints')!r}")

        _dob = next((e for e in craw if (e.get("name") or "") == "Date of birth"), {})
        check("W22b a date input carries the WIRE format the HTML spec fixes for its"
              " type, which is not always what the widget displays",
              "format=YYYY-MM-DD" in (_dob.get("constraints") or "")
              and "min=2020-01-01" in (_dob.get("constraints") or ""),
              f"constraints={_dob.get('constraints')!r}")

        _vol = next((e for e in craw if (e.get("name") or "") == "Volume"), {})
        check("W22c a range input publishes its bounds and step",
              all(t in (_vol.get("constraints") or "") for t in ("min=0", "max=11", "step=1")),
              f"constraints={_vol.get('constraints')!r}")

        # NEGATIVE CONTROL. The whole argument for this feature is that it is free
        # on controls that declare nothing; an unconditional block would pass W22
        # and quietly add a tax to every row of every listing.
        _plain = next((e for e in craw if (e.get("name") or "") == "Nickname"), {})
        check("W22d ...and a field that declares no constraints emits NOTHING",
              bool(_plain) and not (_plain.get("constraints") or ""),
              f"constraints={_plain.get('constraints')!r}")

        # ---- SRT1-SRT6: aria-sort, and a range with no declared scale --------
        # Two live agents on ComponentBench paid for these on the same control.
        # For a "sort lowest to highest" goal the CURRENT direction is the
        # load-bearing fact -- an already-ascending column flips on one click and
        # a descending one gives neither -- and both agents clicked on knowing
        # antd's cycle rather than on anything the page had told them. And
        # `role=slider valuenow=0.85217` with no declared bounds is
        # uninterpretable: one agent derived the scale from an rgba() by hand.
        srp = await browser.new_page(viewport={"width": 900, "height": 700})
        await srp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await srp.goto("about:blank")
        await srp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<table><thead><tr>"
            "<th id=a aria-sort=ascending onclick='void 0' style='width:90px;height:20px'>Amount</th>"
            "<th id=b aria-sort=none onclick='void 0' style='width:90px;height:20px'>Date</th>"
            "<th id=c onclick='void 0' style='width:90px;height:20px'>Notes</th>"
            "</tr></thead><tbody><tr><td>1</td><td>2</td><td>3</td></tr></tbody></table>"
            "<div id=s1 role=slider aria-valuenow=0.85 tabindex=0"
            " style='width:120px;height:18px'></div>"
            "<div id=s2 role=slider aria-valuenow=20 aria-valuemin=0 aria-valuemax=100"
            " tabindex=0 style='width:120px;height:18px'></div></body>")
        await srp.wait_for_timeout(150)
        sr = str(await srp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _row = lambda t: next((l.strip() for l in sr.splitlines()
                               if "ref_" in l and f'"{t}"' in l), "")
        check("SRT1 a sorted column header says WHICH WAY",
              "(sort=ascending)" in _row("Amount"), _row("Amount")[:90])
        check("SRT2 ...and `none` is printed too, because ARIA uses it for "
              "'sortable, not currently sorted' — a different fact from the "
              "attribute being absent",
              "(sort=none)" in _row("Date"), _row("Date")[:90])
        # CONTROL. Sortability is NOT inferred: antd declares it with a class,
        # which is the guess #27/#28 removed from every deciding path.
        check("SRT3 CONTROL: a header declaring no aria-sort gets no flag",
              bool(_row("Notes")) and "sort=" not in _row("Notes"), _row("Notes")[:90])
        _s1 = next((l.strip() for l in sr.splitlines() if "valuenow=0.85" in l), "")
        _s2 = next((l.strip() for l in sr.splitlines() if "valuenow=20" in l), "")
        check("SRT4 a valuenow with no declared bounds says so",
              "no min/max" in _s1, _s1[:110])
        check("SRT5 CONTROL: a slider that DOES declare its bounds gets no such "
              "note — an unconditional one would be the noise #15 priced",
              bool(_s2) and "no min/max" not in _s2, _s2[:110])
        check("SRT6 both notations earn a legend line, and only when they appear",
              "(sort=ascending|descending|none|other)" in sr
              and "the page declares no min/max)" in sr,
              f"legend lines={[l.strip()[:50] for l in sr.splitlines() if l.strip().startswith('- (sort') or 'no min/max' in l][:2]}")
        await srp.close()

        _st = next((e for e in craw if (e.get("name") or "") == "State"), {})
        check("W23 a <select> publishes every option it declares, with a true count",
              "count=3" in (_st.get("options") or "")
              and all(t in (_st.get("options") or "") for t in ("Alabama", "Alaska", "Arizona")),
              f"options={_st.get('options')!r}")
        check("W23c ...each option quoted separately, because ' | ' occurs INSIDE real "
              "option text (python.org ships 'Greek | Ελληνικά')",
              '"Alabama"' in (_st.get("options") or "")
              and (_st.get("options") or "").strip().endswith("]"),
              f"options={_st.get('options')!r}")
        check("W23b ...and a non-select carries no option list",
              not (_zip.get("options") or ""),
              f"options={_zip.get('options')!r}")

        # A DISABLED OPTION IS DECLARED AND DECIDES WHAT A WRITE CAN DO. Live, a
        # prompt select printed `options=["Please select an option", "Option 1",
        # "Option 2"]` while the first was unselectable -- "which option cannot be
        # chosen" was unanswerable from the listing and cost a query_elements call.
        _pk = next((e for e in craw if (e.get("name") or "") == "Pick one"), {})
        _po = _pk.get("options") or ""
        check("W23d a disabled option is marked, and the mark is OUTSIDE the quotes "
              "so the text stays exactly what form_input must be passed",
              '"Please select an option" (disabled)' in _po, f"options={_po!r}")
        check("W23e ...including one disabled by its <optgroup>, which `o.disabled` "
              "does not report and `:disabled` does",
              '"Option 2" (disabled)' in _po, f"options={_po!r}")
        check("W23f CONTROL: a selectable option carries no mark — without this, "
              "marking every option would satisfy W23d/W23e and mean nothing",
              '"Option 1"' in _po and '"Option 1" (disabled)' not in _po,
              f"options={_po!r}")

        # W24 is the one check here that is about a secret rather than a convenience,
        # so it asserts over the WHOLE listing rather than one entry's value field —
        # a future hoist that carried the password onto a wrapper row would satisfy a
        # per-field assertion and still leak.
        check("W24 a filled password's contents appear NOWHERE in the listing",
              "hunter2-SECRET" not in cjson and "hunter2-SECRET" not in str(crow),
              f"leaked={'hunter2-SECRET' in cjson}")
        _pw = next((e for e in craw if (e.get("name") or "") == "Password"), {})
        _pw2 = next((e for e in craw if (e.get("name") or "") == "Confirm"), {})
        check("W24b ...but a filled password is still distinguishable from an empty"
              " one, because withholding both would report an occupied box as blank",
              "filled" in (_pw.get("value") or "") and not (_pw2.get("value") or ""),
              f"filled={_pw.get('value')!r} empty={_pw2.get('value')!r}")

        # THE RENDER IS A SEPARATE LINK, and CLAUDE.md #19 records `detail='brief'`
        # shipping with the collector correct and the row unchanged. Assert the text
        # the agent actually reads, not just the field behind it.
        check("W25 the rendered row carries them, not just the structured entry",
              "format=YYYY-MM-DD" in str(crow) and "count=3" in str(crow)
              and "maxlength=5" in str(crow),
              f"row_sample={str(crow)[:120]!r}")
        await cp.close()

        # ---- W26-W26d: (just appeared). browser-use marks novelty with a `*` prefix
        # computed from the previous step's node-id set; this is the same idea against
        # the mmid registry, and it is the one representational thing they had that we
        # answered only through `delta` — a MODE the agent must know to request, which
        # #30 found inert for its entire life. A per-row flag cannot fail silently.
        #
        # NOT VACUOUS — against the pre-change collector every one of these fails:
        # W26b finds no marker at all (the field did not exist). W26/W26c/W26d are the
        # controls that make the flag worth having: an always-on marker would pass
        # W26b and be pure noise, which is the #15 failure this suite exists to catch.
        np_ = await browser.new_page(viewport={"width": 1280, "height": 900})
        await np_.set_content(
            "<button id=go>Go</button><div id=slot></div>"
            "<script>document.getElementById('go').onclick=function(){"
            "document.getElementById('slot').innerHTML="
            "'<button id=fresh>Fresh action</button>';};</script>"
        )
        await np_.wait_for_timeout(100)
        CALL = "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"
        CALLS = "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()"

        first = await np_.evaluate(CALL)
        check("W26 the FIRST read marks nothing — everything would qualify, and an"
              " always-on flag is noise the reader learns to skip",
              "just appeared" not in str(first),
              f"marked={'just appeared' in str(first)}")

        await np_.click("#go")
        await np_.wait_for_timeout(120)
        second = await np_.evaluate(CALL)
        check("W26b a control the click CREATED is flagged on the row that carries it",
              "Fresh action" in str(second) and "(just appeared)" in str(second),
              f"present={'(just appeared)' in str(second)}")

        # THE CONTROL THAT MATTERS. Marking the new button is easy; not marking the
        # button that was there all along is what makes the flag mean anything.
        _rows = [ln for ln in str(second).splitlines() if "ref_" in ln]
        _go = next((ln for ln in _rows if '"Go"' in ln), "")
        _fresh = next((ln for ln in _rows if "Fresh action" in ln), "")
        check("W26c ...and the pre-existing control is NOT flagged",
              bool(_go) and "just appeared" not in _go and "just appeared" in _fresh,
              f"go={_go[:70]!r}")

        # A re-read with nothing changed must go quiet again, or the flag decays into
        # a permanent decoration of whatever the last action happened to create.
        third = await np_.evaluate(CALL)
        check("W26d ...and a re-read with no further change goes quiet",
              "just appeared" not in str(third),
              f"still_marked={'just appeared' in str(third)}")

        # A SCOPED read must neither emit the flag nor poison the set: it collects one
        # subtree, so seeding from it would make the next whole-page read announce the
        # entire rest of the document as new.
        _sid = None
        for e in await np_.evaluate(CALLS):
            if "Fresh action" in json.dumps(e, default=str):
                _sid = e.get("mmid")
        scoped = await np_.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false, '" + str(_sid) + "'); })()")
        after = await np_.evaluate(CALL)
        check("W26e a scoped read neither flags nor poisons the seen-set",
              "just appeared" not in str(scoped) and "just appeared" not in str(after),
              f"scoped={'just appeared' in str(scoped)} after={'just appeared' in str(after)}")

        # W26f: THE FALSE POSITIVE THAT MADE THE FLAG LIE ABOUT THE DOM. `out` is
        # VIEWPORT-FILTERED on an unscoped string read, so nothing below the fold was
        # ever seeded and every such control was announced `(just appeared)` the
        # moment the page scrolled to it -- contradicting the flag's own contract,
        # that an element scrolling into view is not new. Measured on a page whose
        # form sits below the fold: mmids 6 and 7 are stamped at the FIRST read while
        # the seen-set holds 1 of 7.
        #
        # It was not merely noise. The flag firing on 17 form controls after a scroll
        # was taken as PROOF that they had not been in the DOM, which sent an
        # investigation at the readiness probe instead of here.
        sp = await browser.new_page(viewport={"width": 900, "height": 600})
        await sp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await sp.goto("about:blank")
        await sp.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<button id=top>Top button</button><div style='height:1600px'>spacer</div>"
            "<form><button id=below>Submit the form</button>"
            "<input id=name aria-label='Full name'></form></body>")
        await sp.wait_for_timeout(120)
        await sp.evaluate(CALL)                      # seeds, page at the top
        await sp.evaluate("window.scrollTo(0, 1700)")
        await sp.wait_for_timeout(120)
        scrolled = str(await sp.evaluate(CALL))
        check("W26f a control that was below the fold all along is NOT flagged when "
              "the page scrolls to it",
              "Submit the form" in scrolled
              and "(just appeared)" not in scrolled,
              f"rows={[l.strip() for l in scrolled.splitlines() if 'Submit' in l or 'Full name' in l]}")

        # THE CONTROL, on the same page: a genuinely created element must still be
        # flagged, or W26f could be satisfied by deleting the flag outright.
        await sp.evaluate("document.querySelector('form')"
                          ".insertAdjacentHTML('beforeend', '<button>Brand new</button>')")
        await sp.wait_for_timeout(80)
        after = str(await sp.evaluate(CALL))
        _row = lambda txt, body: next((l for l in body.splitlines() if txt in l), "")
        check("W26g CONTROL: a control created after that read IS still flagged, "
              "while the one that merely scrolled into view stays unflagged",
              "(just appeared)" in _row("Brand new", after)
              and "(just appeared)" not in _row("Submit the form", after),
              f"new={_row('Brand new', after).strip()!r} "
              f"old={_row('Submit the form', after).strip()!r}")
        await sp.close()
        await np_.close()

        # ---- Q1-Q7: search_page and query_elements, the two capabilities that had no
        # equivalent at all. NOT VACUOUS against the pre-change tree: both functions
        # did not exist, so every check below throws rather than fails.
        SEARCH = extract("_searchTextPage")
        QUERY = extract("_queryElementsPage")
        qp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await qp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await qp.goto("about:blank")
        await qp.set_content(
            # A BASE URL IS REQUIRED FOR Q7. set_content lands on about:blank, which
            # has no path, so a relative href cannot be resolved and `el.href` hands
            # back the raw attribute — the property read would look broken while
            # being correct. This is the fixture stating what the page must have,
            # not a workaround.
            "<base href='https://example.test/shop/'>"
            "<main><h1>Order 4471</h1>"
            "<p>Your total is 249.99 EUR, shipped Tuesday.</p>"
            "<table><tr><td>Widget</td><td>19.99</td></tr>"
            "<tr><td>Gizmo</td><td>230.00</td></tr>"
            "<tr><td>Shipping</td><td>0.00</td></tr></table>"
            "<a href='/receipt.pdf'>Receipt</a><a href='/again'>Reorder</a>"
            "<p style='display:none'>SECRET hidden marker 9999</p>"
            # Q2b: visibility:hidden, which a BARE checkVisibility() does not
            # catch (#36). Harmless while the walk only skipped matches; load
            # bearing now that it BUILDS text, because an unrendered subtree would
            # otherwise contribute to its ancestors' context.
            "<p style='visibility:hidden'>PHANTOM marker 8888</p>"
            "<p>visible sibling <span style='visibility:hidden'>GHOSTWORD</span> tail</p>"
            # Q1c-Q1f: PROSE WITH INLINE MARKUP — the shape the own-text walk
            # mutilated. The <a> and <b> must sit INSIDE a sentence whose
            # remaining words are plain text nodes, because that is the only
            # arrangement where the old code produced a holed string; a link on
            # its own line was always findable and would make these vacuous.
            "<p id='prose'>The <a href='/m'>mole</a> is a <b>base unit</b> for "
            "amount of substance.</p>"
            # Two BLOCK children, so their text must not fuse into "alphabeta".
            "<ul><li>alpha</li><li>beta</li></ul>"
            "</main><footer><p>249.99 appears here too</p></footer>"
            "<div id=h></div>"
            "<script>var r=document.getElementById('h').attachShadow({mode:'closed'});"
            "r.innerHTML='<p>inside closed root: token ZX9</p>';</script>"
        )
        await qp.wait_for_timeout(150)

        async def search(pat, **kw):
            return await qp.evaluate(
                "(function(){ " + SEARCH + "; return _searchTextPage("
                + json.dumps(pat) + ", " + json.dumps(kw) + "); })()")

        async def query(sel, **kw):
            return await qp.evaluate(
                "(function(){ " + QUERY + "; return _queryElementsPage("
                + json.dumps(sel) + ", " + json.dumps(kw) + "); })()")

        r = await search("249.99")
        check("Q1 search_page finds text and returns the true total across the page",
              r.get("total") == 2 and any("249.99" in (h.get("context") or "") for h in r["hits"]),
              f"total={r.get('total')} hits={len(r.get('hits') or [])}")

        # CONTEXT MUST BEAT THE ELEMENT THE MATCH LIVES IN. Found live on a Wikipedia
        # GDP table: every hit was an <a> whose entire text was the match, so the
        # context window had nothing to add and three correct hits came back as three
        # bare words — on exactly the page shape ("where is the value") this tool is
        # for. The climb takes the nearest ancestor that contains MORE than the match.
        r = await search("Gizmo")
        check("Q1b a match that fills its own element takes context from the row above it",
              bool(r["hits"]) and "230.00" in r["hits"][0]["context"],
              f"context={r['hits'][0]['context']!r}" if r.get("hits") else "no hits")

        # ---- Q1c-Q1f: the own-text walk mutilated every sentence containing an
        # inline element. It collected DIRECT TEXT NODES ONLY and used that string
        # both to match against and to quote back, so Wikipedia's lead sentence
        # came back as "The (symbol ) is a , the in the (SI) for ." — every linked
        # term gone, no marker, still reading as a finished sentence. Measured at
        # 8-16% of text-bearing elements across five real pages. The ancestor climb
        # that would have repaired it is gated on the match FILLING its element,
        # which is exactly the case this is not.
        r = await search("for amount", contextChars=80)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1c context keeps the words that sit in inline children",
              "mole" in ctx and "base unit" in ctx, f"context={ctx!r}")

        # A phrase that STRADDLES a text node and an element could not match at
        # all: "mole" lived in the <a> and " is a " in the parent's text, so
        # neither string ever contained the whole phrase.
        r = await search("mole is a")
        check("Q1d a phrase spanning an inline boundary is findable",
              r.get("total") == 1, f"total={r.get('total')}")

        # ATTRIBUTION IS UNCHANGED, and this is what proves the fix did not buy
        # correct text by reporting every match once per level of nesting (#32).
        r = await search("base unit")
        check("Q1e a match inside a child is still reported ONCE, by the child",
              r.get("total") == 1 and (r["hits"][0]["tag"] == "b"),
              f"total={r.get('total')} tag={r['hits'][0]['tag'] if r.get('hits') else None}")

        # SEPARATOR CONTROL. Joining children with nothing would fuse two block
        # siblings into "alphabeta" and invent a match that is on no screen.
        r = await search("alphabeta")
        check("Q1f block-level siblings do not fuse into a false match",
              r.get("total") == 0, f"total={r.get('total')}")

        # ---- Q1g/Q1h: CSS WHITE-SPACE IS A DECLARATION, AND `\n` MUST SURVIVE IT.
        # Every text node used to go through /\s+/g, so a <pre> came back as one
        # unbroken line. Measured live on an RFC: a regex ending `[^\n]*` matched
        # from its heading to the END OF THE DOCUMENT, because no newline survived
        # for it to stop at -- and the "context" was then the whole 26KB body no
        # matter how small context_chars was. Every RFC, man page and code block on
        # the web is a <pre>.
        pre = await browser.new_page(viewport={"width": 1280, "height": 1600})
        await pre.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await pre.goto("about:blank")
        await pre.set_content(
            "<!doctype html><meta charset=utf-8><body>"
            "<pre>5.2.  The 425 Status Code\nIntermediaries MUST forward it.</pre>"
            "<p>wrapped  prose   collapses   runs</p></body>")
        await pre.wait_for_timeout(150)

        async def psearch(pat, **kw):
            o = dict(regex=True, contextChars=40, **kw)
            return await pre.evaluate(
                "(function(){ " + SEARCH + "; return _searchTextPage("
                + json.dumps(pat) + ", " + json.dumps(o) + "); })()")

        r = await psearch(r"5\.2\.\s+The 425[^\n]*")
        hit = (r.get("hits") or [{}])[0].get("match", "")
        check("Q1g a newline-anchored regex stops at the <pre>'s own line break",
              r.get("total") == 1 and hit.strip() == "5.2.  The 425 Status Code",
              f"total={r.get('total')} match={hit[:70]!r}")
        # THE CONTROL: collapsing must still happen where the page did NOT declare
        # whitespace significant, or this fix would simply stop normalising prose.
        r = await psearch(r"wrapped prose collapses runs")
        check("Q1h CONTROL: ordinary prose still collapses its whitespace runs",
              r.get("total") == 1, f"total={r.get('total')}")
        await pre.close()

        # ---- Q1i-Q1m: THE CLIMB, which produced THREE separate live failures from
        # one condition. It fired only when `full.trim() === m[0].trim()` -- when the
        # match EXACTLY FILLED its element -- which is almost never true of the shape
        # it most needs to handle. A metadata block puts the label and a colon in one
        # element, so the match is one character short of filling it and the climb was
        # skipped: `<dt>Published:</dt>` searched for "Published" returned the bare
        # label at context_chars=300, and `<a>Errata-ID: 1543</a>` searched for "1543"
        # returned a 15-char window at context_chars=600. Both are how every spec
        # header and registry record on the web is marked up.
        meta = await browser.new_page(viewport={"width": 1280, "height": 900})
        await meta.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await meta.goto("about:blank")
        await meta.set_content(
            "<!doctype html><meta charset=utf-8><body>"
            "<dl><dt>Published:</dt><dd>2026-10-02</dd>"
            "<dt>Errata-ID: 1543</dt><dd>Verified</dd></dl>"
            # Q1j: declared columns. The climb used to reach the row and then quote
            # it through innerText with every boundary collapsed, so label, value and
            # rank arrived as `المساحة 1862 كم² (178)` -- one string a reader can take
            # for a single quantity.
            "<table><tr><td>Area</td><td>1862</td><td>(178)</td></tr></table>"
            # Q1k: two matches inside ONE element, with a context window bigger than
            # the element, so both windows cover all of it.
            "<pre>SIGQUIT      3           3\nSIGUSR1     10          30\n</pre>"
            # Q1n: THE OVER-CLIMB SHAPE. A short <a> inside a list item that carries
            # its own distinguishing metadata, inside a LONG list. The record is the
            # <li>; the <ul> is the collection. Measured live on two sites: the climb
            # walked to the collection and every hit quoted the same run of siblings,
            # costing 1-2 calls each. The list must be long enough that quoting it
            # would be obviously wrong.
            "<ul>"
            "<li><a href=/a>Alpha Report</a> <span>(edition 11, id 431)</span></li>"
            "<li><a href=/b>Beta Report</a> <span>(edition 22, id 432)</span></li>"
            "<li><a href=/c>Gamma Report</a> <span>(edition 33, id 433)</span></li>"
            "<li><a href=/d>Delta Report</a> <span>(edition 44, id 434)</span></li>"
            "</ul>"
            # Q1o-Q1q: THE UNDER-CLIMB, four live sightings in one eval. #43 set the
            # climb to one hop arguing "from a cell you reach the ROW" -- true only
            # when the match is a DIRECT text child of the cell, which real pages
            # almost never do. Wrap it in ANYTHING and one hop reaches the CELL, a
            # FIELD of the record. Each of these three is a verbatim live shape, and
            # each returned the label alone with the answer in the next cell.
            # Q1o: postgresql.org error-code table.
            "<table>"
            "<tr><td><code>serialization_failure</code></td><td>40001</td></tr>"
            "<tr><td><code>deadlock_detected</code></td><td>40P01</td></tr>"
            "</table>"
            # Q1p: httpd.apache.org module metadata -- the label is itself a LINK
            # inside a <th>, so the <th>'s whole text IS the match.
            "<table><tr><th><a href=/m>Module Identifier:</a></th>"
            "<td>info_module</td></tr></table>"
            # Q1q: html.spec.whatwg.org element metadata -- a <dl> whose <dt> wraps
            # a link. Two hops: the <dt> is a field, the <dl> is the record.
            "<dl><dt><a href=/cm>Content model</a></dt>"
            "<dd>Phrasing content, but there must be no meter element descendants.</dd>"
            "</dl>"
            "</body>")
        await meta.wait_for_timeout(150)

        async def msearch(pat, **kw):
            return await meta.evaluate(
                "(function(){ " + SEARCH + "; return _searchTextPage("
                + json.dumps(pat) + ", " + json.dumps(kw) + "); })()")

        r = await msearch("Published", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1i a label that NEARLY fills its element still reaches its value",
              "2026-10-02" in ctx, f"context={ctx!r}")

        r = await msearch("1543", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1i2 ...and so does a value sharing its element with a label",
              "Verified" in ctx, f"context={ctx!r}")

        r = await msearch("Area", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1j a row's declared columns are separated, not fused into one string",
              "Area | 1862 | (178)" in ctx, f"context={ctx!r}")

        # TWO MATCHES IN ONE ELEMENT MUST BE TELLABLE APART. Reported live as a
        # counting bug ("4 matches are 2 positions reported twice") and re-derived
        # offline as not one: the total was right every time and the two hits were
        # distinct. What was missing is that nothing said WHERE in the quoted window
        # each match sat, so two correct hits came back byte-identical and the agent
        # concluded the rows it wanted were absent -- when they were inside both
        # windows, unmarked.
        r = await msearch("SIGQUIT|SIGUSR1", regex=True, contextChars=120)
        hs = r.get("hits") or []
        check("Q1k two matches inside one element are distinguishable",
              r.get("total") == 2 and len(hs) == 2
              and hs[0].get("at") != hs[1].get("at")
              and all(h.get("at") is not None for h in hs),
              f"total={r.get('total')} ats={[h.get('at') for h in hs]}")
        check("Q1k2 ...and `at` really points at the match inside the quoted context",
              all(h["context"][h["at"]:h["at"] + len(h["match"])] == h["match"] for h in hs),
              "; ".join(f"at={h.get('at')} slice="
                        f"{h['context'][h.get('at', 0):h.get('at', 0) + len(h['match'])]!r}"
                        for h in hs))

        # THE INVARIANT THE COLUMN SEPARATOR MUST NOT BREAK: whatever is rendered
        # into the context, the match is still in there verbatim. A caller that
        # cannot find the match inside the text quoted back at it has to doubt both.
        bad = []
        for pat, kw in (("Published", {"contextChars": 300}), ("Area", {"contextChars": 300}),
                        ("1862", {"contextChars": 40}), ("Verified", {"contextChars": 200})):
            rr = await msearch(pat, **kw)
            for h in (rr.get("hits") or []):
                if h["match"] not in h["context"]:
                    bad.append(f"{pat}: {h['context']!r}")
        # Q1n/Q1n2: the climb stops at the RECORD, not the COLLECTION. One hop from
        # the <a> is the <li>, which carries the metadata that distinguishes this
        # entry from its siblings; two hops is the <ul>, which is every entry and
        # therefore identifies none of them.
        r = await msearch("Gamma Report", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1n a link in a list reaches its own record's metadata",
              "edition 33" in ctx and "id 433" in ctx, f"context={ctx!r}")
        check("Q1n2 ...and NOT the sibling records, which would identify nothing",
              "Alpha Report" not in ctx and "Delta Report" not in ctx, f"context={ctx!r}")

        # Q1o-Q1q: the climb reaches the RECORD even when the match is wrapped. All
        # three FAIL against the one-hop rule, which is what makes them worth having.
        r = await msearch("serialization_failure", contextChars=120)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1o a match WRAPPED in a cell still reaches its row's other cells",
              "40001" in ctx, f"context={ctx!r}")
        # THE CONTROL that the record rule did not simply become the old 4-hop leak:
        # <tr> is the record, <table> is the collection, and the sibling ROW must not
        # appear -- otherwise a two-row lookup quotes an answer belonging to neither.
        check("Q1o2 CONTROL: ...and NOT the sibling row, which is a different record",
              "deadlock_detected" not in ctx and "40P01" not in ctx, f"context={ctx!r}")

        r = await msearch("Module Identifier", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1p a label that is a LINK inside a <th> reaches its value cell",
              "info_module" in ctx, f"context={ctx!r}")

        r = await msearch("Content model", contextChars=200)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1q a <dt> wrapping a link reaches the <dd> beside it",
              "Phrasing content" in ctx, f"context={ctx!r}")

        check("Q1m CONTROL: context always contains the match verbatim",
              not bad, "; ".join(bad))
        await meta.close()

        # ---- Q1aa-Q1ae: WHEN NO TAG DECLARES THE RECORD, THE REPETITION DOES.
        # #47 targets the nearest DECLARED record (tr/li/dl/figure/article) and
        # falls back to ONE hop when none is in range. Against a chain of
        # wrappers that all carry the same string that hop is a no-op. Measured
        # live in eval 6 on a Vuetify cart button: six levels of wrapper, every
        # one reading "Korzina", the count badge at the top of them, the caller
        # asking for 120 context chars and getting 7.
        # A record is one of SEVERAL SIBLINGS OF THE SAME KIND -- the tree's own
        # repetition rule (#27). "Same kind" is tag+class when the author
        # declares a class, else exact subtree-shape equality.
        rec = await browser.new_page(viewport={"width": 1280, "height": 900})
        await rec.goto("about:blank")

        async def rsearch(pat, **kw):
            o = dict(regex=False, caseSensitive=False, contextChars=120,
                     maxResults=5, cssScope=None); o.update(kw)
            return await rec.evaluate(
                "(function(){ " + SEARCH + "; return _searchTextPage(" +
                json.dumps(pat) + ", " + json.dumps(o) + "); })()")

        # The eval-6 chain, verbatim in SHAPE. Note the two div.menu-btn siblings
        # hold DIFFERENT contents -- a cart widget and a profile link -- which is
        # why the kind test has to read the declared class rather than compare
        # subtrees: subtree equality calls these two different and misses it.
        await rec.set_content(
            "<header><div class=menu-btn>"
            "<div class=v-badge><div class=v-badge__wrapper>"
            "<button class=v-btn><span class=v-btn__content>"
            "<div class=label>Korzina</div></span></button>"
            "<span class=v-badge__badge>3 items, 1240 RUB</span>"
            "</div></div></div>"
            "<div class=menu-btn><a href=/x><span>Profile</span></a></div></header>")
        r = await rsearch("Korzina")
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1aa a match buried in same-text wrappers reaches the widget that "
              "holds its badge, six levels up",
              "1240" in ctx, f"context={ctx!r}")

        # The class branch is not decoration: strip the classes and the same
        # markup must fall back to subtree shape, which here correctly refuses
        # (the two wrappers are genuinely different shapes) -- so this pins that
        # the DECLARED class is what carries the Vuetify case.
        await rec.set_content(
            "<main><div class=cards>"
            "<div class=card><div><a href=/a><span>Olives</span></a></div><div>229 RUB</div></div>"
            "<div class=card><div><a href=/b><span>Capers</span></a></div><div>189 RUB</div></div>"
            "</div></main>")
        r = await rsearch("Olives")
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1ab a card that NO tag declares is found by its repeated class, "
              "so the price beside the name comes back",
              "229" in ctx, f"context={ctx!r}")
        check("Q1ab2 CONTROL: ...and NOT the sibling card, which is a different "
              "record -- the collection is never the context",
              "Capers" not in ctx and "189" not in ctx, f"context={ctx!r}")

        # Q1ab3/Q1ab4: A STATE CLASS MUST NOT MAKE THE SELECTED ITEM A
        # DIFFERENT KIND FROM ITS OWN SIBLINGS.
        # Every UI kit marks the current item by ADDING a token, so class-list
        # EQUALITY calls it a different kind and the climb falls back to one
        # hop -- for exactly the element a user asks about most. DEMONSTRATED
        # by an uninformed audit on the Vuetify rail shape: 'Basket 7 items'
        # for a plain div.menu-btn, bare 'Basket' for the identical element
        # carrying `menu-btn active`. #30 fixed this same defect in `shapeOf`
        # ("the chosen option's extra state class split three siblings into
        # runs of 2 and 1") and it was rebuilt here afterwards.
        _rail = ("<header><div class=menu-btn><div class=v-badge>"
                 "<div class=v-badge__wrapper><button class=v-btn>"
                 "<span class=v-btn__content><div class=label>Orders</div>"
                 "</span></button><span class=v-badge__badge>12 pending</span>"
                 "</div></div></div>"
                 "<div class='menu-btn {S}'><div class=v-badge>"
                 "<div class=v-badge__wrapper><button class=v-btn>"
                 "<span class=v-btn__content><div class=label>Basket</div>"
                 "</span></button><span class=v-badge__badge>7 items</span>"
                 "</div></div></div></header>")
        await rec.set_content(_rail.replace("{S}", "active"))
        await rec.wait_for_timeout(120)
        r = await rsearch("Basket")
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1ab3 the SELECTED sibling, which carries an extra state class, "
              "still reaches its own record",
              "7 items" in ctx, f"context={ctx!r}")

        # THE CONTROL that this is about the state token and not about the
        # markup: delete the one word and the plain sibling behaves the same.
        await rec.set_content(_rail.replace("{S}", ""))
        await rec.wait_for_timeout(120)
        r = await rsearch("Basket")
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1ab4 CONTROL: ...and so does the plain sibling, so the fix is "
              "about the added token rather than the shape",
              "7 items" in ctx, f"context={ctx!r}")

        # #43's defect, which this must not re-open: peer records in a list.
        # Here the records declare NO class at all, so only subtree equality can
        # separate them -- the branch Q1ab's classes never exercise.
        await rec.set_content(
            "<main><div><div><a href=/1>First book</a></div>"
            "<div><a href=/2>Second book</a></div>"
            "<div><a href=/3>Third book</a></div></div></main>")
        r = await rsearch("Second", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1ac CONTROL: unclassed peer records are separated by subtree "
              "shape, so a link does not quote the whole list (#43)",
              "First" not in ctx and "Third" not in ctx, f"context={ctx!r}")

        # The candidate that counted CONTROLS instead climbed this into four
        # messages, because a <div> row is in nobody's control selector -- #18's
        # second-opinion defect. Recorded in OPEN.md 4d as the rejected variant.
        await rec.set_content(
            "<main><div class=box>"
            "<div class=msg><div class=who>Alexander Pierce</div>"
            "<div class=txt>Is this really free?</div></div>"
            "<div class=msg><div class=who>Sarah Bullock</div>"
            "<div class=txt>You better believe it</div></div>"
            "<div class=msg><div class=who>Alexander Pierce</div>"
            "<div class=txt>Wanna join?</div></div></div></main>")
        r = await rsearch("Sarah", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1ad CONTROL: a message row is the record, so the thread above and "
              "below it is not quoted",
              "You better believe it" in ctx and "Wanna join" not in ctx
              and "really free" not in ctx, f"context={ctx!r}")

        # A landmark is never ONE record, however the page nests it. Without the
        # stop set a lone control inside nested bare divs climbs to <main>.
        await rec.set_content(
            "<main><div><div><div><a href=/only>Solo</a></div></div></div>"
            "<p>Unrelated paragraph that must not become the context.</p></main>")
        r = await rsearch("Solo", contextChars=300)
        ctx = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q1ae CONTROL: with nothing repeated anywhere, the climb stops at "
              "the landmark rather than quoting the page",
              "Unrelated paragraph" not in ctx, f"context={ctx!r}")
        await rec.close()

        # ---- KFF1/KFF1b: NO SECOND OPINION ABOUT WHAT A CONTROL IS.
        # `isInteractive` runs at the top of the walk, so everything reaching
        # `keepForFind` is ALREADY a control -- and that gate re-decided it with
        # a NARROWER list, under a comment saying in capitals that two
        # predicates disagreeing cost 60% of a measured accuracy gap (#18). It
        # omitted summary, contenteditable, canvas, audio|video[controls] and
        # editor hosts, so a page that supplied a NAME still lost the element.
        # Demonstrated by an uninformed audit; no ruler here could see it,
        # because Mind2Web's targets are all a/button/form tags.
        kff = await browser.new_page(viewport={"width": 1280, "height": 900})
        await kff.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await kff.goto("about:blank")
        await kff.set_content(
            "<main style='height:4000px'>"
            + "".join(f"<button style='display:block;margin:200px 0'>Btn {i}</button>"
                      for i in range(12))
            + "<canvas aria-label='Sales chart' width=300 height=200></canvas>"
            + "<video controls aria-label='Intro video' width=200></video>"
            + "<details><summary>More</summary>body</details></main>")
        await kff.wait_for_timeout(150)
        _rows = await kff.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        _tags = {e.get("tag"): (e.get("name") or e.get("label") or "")
                 for e in _rows if e.get("tag") in ("canvas", "video", "summary")}
        check("KFF1 a NAMED canvas, video and summary below the fold survive "
              "into find's search space -- isInteractive admitted them and "
              "nothing narrower may drop them again",
              _tags.get("canvas") == "Sales chart"
              and _tags.get("video") == "Intro video"
              and "summary" in _tags, f"found={_tags}")

        # THE CONTROL that this widened the STRUCTURED path only. #26 measured
        # listing every offscreen row in the UNSCOPED STRING listing at +51%
        # tokens and rejected it; that path short-circuits before this gate, and
        # the claim is checked rather than reasoned.
        _str = str(await kff.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("KFF1b CONTROL: the unscoped STRING listing is still "
              "viewport-scoped, so #26's +51% trade is not re-opened",
              "Sales chart" not in _str and "Intro video" not in _str,
              _str[:160].replace(chr(10), " "))
        await kff.close()

        # ---- Q1r-Q1w: A FORCED LINE BREAK IS TEXT (#48's last open item).
        #
        # <br> has no children, so the walk built '' for it and add() dropped it --
        # fusing the lines either side. Measured: <th>Mean<br>(deg. C)</th> built
        # `Mean(deg. C)`, a string on NO screen, where innerText gives
        # `Mean\n(deg. C)`. Wrong in both directions at once, which is why the
        # false-positive control below matters as much as the hit.
        brp = await browser.new_page(viewport={"width": 900, "height": 700})
        await brp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await brp.goto("about:blank")
        await brp.set_content(
            "<!doctype html><meta charset=utf-8><body>"
            "<table><tr><th>Mean<br>(deg. C)</th><td>12.3</td></tr></table>"
            "<pre>alpha one\nbeta two</pre>"
            "<address>Acme Ltd<br>12 High St<br>London</address></body>")
        await brp.wait_for_timeout(60)

        async def bsearch(pat, **o):
            return await brp.evaluate(
                "(a) => { " + SEARCH + "; return _searchTextPage(a[0], a[1]); }",
                [pat, dict({"contextChars": 80}, **o)])

        r = await bsearch("Mean (deg. C)")
        check("Q1r a literal space matches a <br>-induced line break",
              (r.get("total") or 0) >= 1,
              f"total={r.get('total')} hits={len(r.get('hits') or [])}")

        # THE OTHER DIRECTION, and it is the one that proves the fusion is gone
        # rather than merely papered over by the whitespace rule: the fused string
        # used to HIT, which is a false positive for text the page does not contain.
        r = await bsearch("Mean(deg. C)")
        check("Q1s CONTROL: the FUSED form no longer matches — it is on no screen",
              (r.get("total") or 0) == 0, f"total={r.get('total')}")

        # The <br> must contribute a NEWLINE, not a space: that is what innerText
        # renders, and agreeing with it is what stops search_page and get_page_text
        # describing one page differently (#30, #48).
        r = await bsearch(r"Acme Ltd\n12 High St", regex=True)
        check("Q1t a regex sees a REAL newline across <br>, as innerText does",
              (r.get("total") or 0) >= 1, f"total={r.get('total')}")

        # #39's RFC case: the regex path is untouched, so a newline-anchored
        # pattern still stops at the end of a <pre> line rather than running on.
        r = await bsearch(r"alpha [^\n]*", regex=True)
        _m = (r.get("hits") or [{}])[0].get("match", "")
        check("Q1u CONTROL: the regex path is untouched — [^\\n]* still stops at "
              "the line end", "beta" not in _m, f"match={_m!r}")

        # ONE LINE PER HIT. The result prints `  <tag ref_N> …context…`; a raw
        # newline puts the rest on a line with no tag and no ref, where it reads as
        # a separate finding. Swept over every hit at three budgets, because the
        # match itself can hold the newline now that a literal space matches one.
        bad2 = []
        for cn in (20, 80, 200):
            for pat in ["Mean (deg. C)", "deg. C", "alpha one", "Acme Ltd 12 High St",
                        "12.3", "London"]:
                rr = await bsearch(pat, contextChars=cn)
                for h in (rr.get("hits") or []):
                    c, m, at = h.get("context") or "", h.get("match") or "", h.get("at")
                    if "\n" in c or "\n" in m:
                        bad2.append(f"{pat!r}@{cn}: raw newline")
                    elif m and m not in c:
                        bad2.append(f"{pat!r}@{cn}: match not in context")
                    elif isinstance(at, int) and m and c[at:at + len(m)] != m:
                        bad2.append(f"{pat!r}@{cn}: @{at} misplaced")
        check("Q1v no hit carries a raw newline, in the match or the context",
              not bad2, "; ".join(bad2[:3]))
        check("Q1w CONTROL: ...and the PRINTED match is still findable at the "
              "PRINTED offset — the invariant Q1m pins, held in display terms",
              not bad2, "; ".join(bad2[:3]))
        await brp.close()

        # ---- Q1x-Q1z2: TWO CORRECT HITS THAT PRINT IDENTICALLY (#47).
        #
        # Reported by the T9 agents of BOTH #47 evals, independently: two matches
        # came back identical in every printed field, which reads as one position
        # reported twice. The count was right; nothing printed differed. Measured
        # before changing anything: with refs present the rows ALREADY differ, so
        # this is the first search on a document, before any read_page has stamped
        # mmids (#32).
        dupp = await browser.new_page(viewport={"width": 900, "height": 700})
        await dupp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await dupp.goto("about:blank")

        async def dsearch(body, pat="Welsh", **o):
            await dupp.set_content(
                "<!doctype html><meta charset=utf-8><body>" + body + "</body>")
            await dupp.wait_for_timeout(50)
            return await dupp.evaluate(
                "(a) => { " + SEARCH + "; return _searchTextPage(a[0], a[1]); }",
                [pat, dict({"contextChars": 60}, **o)])

        # Rendered EXACTLY as mcp_server renders it, or the check passes on a
        # formatter of its own and proves nothing about what the agent reads.
        def drow(h):
            ref = f" ref_{h['ref']}" if h.get("ref") else ""
            mt = h.get("match") or ""
            loc = (f' "{mt}"@{h["at"]}'
                   if mt and (h.get("context") or "") != mt
                   and isinstance(h.get("at"), int) else "")
            sc, nth = h.get("scope"), h.get("nth")
            where = (f" [in {sc}]" if sc
                     else (f" [#{nth} in document order]" if nth else ""))
            return f'<{h.get("tag","?")}{ref}{loc}>{where} {h.get("context","")}'

        LOCGOV = ("<main><h2>Collections</h2><table><tr><td>Welsh</td>"
                  "<td>1,204</td></tr></table></main>"
                  "<footer><h2>Also available</h2><table><tr><td>Welsh</td>"
                  "<td>1,204</td></tr></table></footer>")
        r = await dsearch(LOCGOV)
        rows = [drow(h) for h in (r.get("hits") or [])]
        check("Q1x two hits in DIFFERENT elements no longer print identically",
              len(rows) == 2 and len(set(rows)) == 2, " || ".join(rows))

        # THE PREFERRED RUNG, and the reason it is preferred: an id LOCATES and is
        # ACTIONABLE, where an ordinal is only a tie-break.
        IDS = ("<main><table id=collections><tr><td>Welsh</td><td>1,204</td></tr>"
               "</table></main><footer><table id=also><tr><td>Welsh</td>"
               "<td>1,204</td></tr></table></footer>")
        r = await dsearch(IDS)
        scopes = sorted((h.get("scope") or "") for h in (r.get("hits") or []))
        check("Q1x2 ...and a declared id is used in preference to the ordinal",
              scopes == ["#also", "#collections"], f"scopes={scopes}")

        # THE CLAIM IS THAT THE id CAN BE HANDED BACK, so hand it back. A scope
        # that does not narrow is a locator dressed up as an action.
        r2 = await dsearch(IDS, cssScope="#also")
        check("Q1x3 ...and that id really works as css_scope — one hit, not two",
              (r2.get("total") or 0) == 1, f"total={r2.get('total')}")

        # HTML says an id is unique and pages ship duplicates anyway. A css_scope
        # that silently picks the first is worse than no scope at all, so the
        # uniqueness is VERIFIED rather than trusted, and this falls back.
        DUP = ("<main><table id=dup><tr><td>Welsh</td><td>1,204</td></tr></table>"
               "</main><footer><table id=dup><tr><td>Welsh</td><td>1,204</td>"
               "</tr></table></footer>")
        r = await dsearch(DUP)
        hs = r.get("hits") or []
        check("Q1y a DUPLICATE id falls back to the ordinal rather than lying",
              len(hs) == 2 and not any(h.get("scope") for h in hs)
              and sorted(h.get("nth") for h in hs) == [1, 2],
              f"scopes={[h.get('scope') for h in hs]} nths={[h.get('nth') for h in hs]}")

        # CONTROLS. A discriminator that fires on rows which already differ is the
        # noise #15 priced and #37 removed from `near=`; one that fires on a lone
        # hit is worse, because it implies a sibling that does not exist.
        r = await dsearch("<main><p>Welsh is spoken here.</p></main>")
        hs = r.get("hits") or []
        check("Q1z CONTROL: a single hit carries NO discriminator",
              len(hs) == 1 and not hs[0].get("scope") and not hs[0].get("nth"),
              f"hit={hs[0] if hs else None}")

        r = await dsearch("<main><p>Welsh one</p><p>Welsh two</p></main>")
        hs = r.get("hits") or []
        check("Q1z2 CONTROL: two hits that ALREADY print differently get none either",
              len(hs) == 2 and not any(h.get("scope") or h.get("nth") for h in hs),
              f"rows={[drow(h) for h in hs]}")
        await dupp.close()

        # THE CONTROL THAT MAKES IT TRUSTWORTHY. A grep that reads hidden templates
        # answers "does this page say X" with text no user can see.
        r = await search("SECRET hidden marker")
        check("Q2 ...and does NOT match text the page is not rendering",
              r.get("total") == 0, f"total={r.get('total')}")

        r = await search("PHANTOM marker")
        check("Q2b ...including text hidden by visibility, not just display",
              r.get("total") == 0, f"total={r.get('total')}")

        # The sharper half: an invisible span INSIDE a visible sentence must not
        # reach that sentence's context either. A bare visibility test lets the
        # ancestor inherit text no one can see.
        r = await search("visible sibling", contextChars=60)
        _c = (r["hits"][0]["context"] if r.get("hits") else "")
        check("Q2c ...and an invisible child does not leak into a visible parent",
              "GHOSTWORD" not in _c, f"context={_c!r}")

        r = await search("token ZX9")
        check("Q3 ...and reaches inside a CLOSED shadow root",
              r.get("total") == 1, f"total={r.get('total')}")

        r = await search("[0-9]+\\.[0-9]{2}", regex=True, cssScope="table")
        check("Q4 regex + css_scope confine the search to one region",
              r.get("total") == 3, f"total={r.get('total')} (19.99, 230.00, 0.00)")

        r = await search("249.99", contextChars=5)
        check("Q5 context is bounded and marked when it is cut",
              bool(r["hits"]) and "…" in r["hits"][0]["context"]
              and len(r["hits"][0]["context"]) < 40,
              f"context={r['hits'][0]['context']!r}" if r.get("hits") else "no hits")

        r = await query("table tr")
        check("Q6 query_elements counts what the listing cannot — table rows",
              r.get("total") == 3, f"total={r.get('total')}")

        # COUNTING MUST SURVIVE THE CAP, or the one question this tool exists for
        # is the one it cannot answer on a big page.
        r = await query("td", maxResults=2)
        check("Q6b ...and the total is the TRUE count even when rows are capped",
              r.get("total") == 6 and r.get("shown") == 2,
              f"total={r.get('total')} shown={r.get('shown')}")

        # Q6c-Q6f: A COUNT WITH NO VISIBILITY SIGNAL CANNOT SEE A HIDDEN APP.
        # `total` is documented as never capped and never filtered and that
        # contract is right — counting is this tool's purpose. But with ONLY that
        # number, one `display:none` on an application's root hides the entire
        # app and every recorded count assertion still passes. Measured on the
        # real page function before the fix: `#grid tr` = 5 before AND after.
        # 29% of the assertions in this repo's own recorded flows are a bare
        # count, and `search_page` has been visibility-filtered since #39 — so
        # the two tools disagreed about one page and the one whose whole job is
        # counting was the blind one.
        r = await query("table tr")
        base_t, base_v = r.get("total"), r.get("visible")
        check("Q6c a visible count is reported ALONGSIDE the total",
              base_t == 3 and base_v == 3, f"total={base_t} visible={base_v}")

        # BODY, not the table: the fixture's table lives inside a shadow root,
        # which `_queryElementsPage` pierces and `document.querySelector` does
        # not. Hiding the whole document is also the closer match to the real
        # scenario — one `display:none` on an application's root.
        await qp.evaluate("document.body.style.display='none'")
        r = await query("table tr")
        check("Q6d hiding the container drops `visible` to 0 while `total` is "
              "unchanged (the DOM really does still have those rows)",
              r.get("total") == 3 and r.get("visible") == 0,
              f"total={r.get('total')} visible={r.get('visible')}")

        # visibility:hidden is the case a BARE checkVisibility() misses — #36
        # priced that hole at a probe reporting 3.81% identity loss where the
        # truth was 0.00%.
        await qp.evaluate("document.body.style.display='';"
                            "document.body.style.visibility='hidden'")
        r = await query("table tr")
        check("Q6e ...and `visibility:hidden` is caught too, which a bare "
              "checkVisibility() would not see",
              r.get("total") == 3 and r.get("visible") == 0,
              f"total={r.get('total')} visible={r.get('visible')}")

        # THE CONTROL. Without it, "always report 0 visible" would pass Q6d and
        # Q6e and the signal would mean nothing.
        await qp.evaluate("document.body.style.visibility=''")
        r = await query("table tr")
        check("Q6f CONTROL: restoring the container restores `visible` "
              "(a counter hardwired to 0 would pass Q6d/Q6e)",
              r.get("total") == 3 and r.get("visible") == 3,
              f"total={r.get('total')} visible={r.get('visible')}")

        r = await query("a", attributes=["href"])
        hrefs = [(x.get("attrs") or {}).get("href", "") for x in r["rows"]]
        # The count is coupled to the fixture (3 links: receipt, reorder, and the
        # one inside Q1c's prose sentence). The INVARIANT is the `startswith` —
        # every href resolved through the property, so a relative attribute like
        # '/m' comes back absolute rather than raw.
        check("Q7 attributes are read off the property, so href comes back absolute",
              len(hrefs) == 3 and all(h.startswith("http") for h in hrefs),
              f"hrefs={hrefs}")

        r = await query("th|||bad")
        check("Q7b an invalid selector is reported, not silently answered as 'none found'",
              bool(r.get("error")), f"error={r.get('error')!r}")

        # ---- Q9: include_text CROSSES A SHADOW BOUNDARY, like read_page does.
        # `innerText`/`textContent` both stop at the boundary, so a custom element
        # rendering its content inside its own shadow root came back as just its
        # light-DOM heading. read_page names the same element from the same content
        # (#29/SH1, extended in #37), so the two tools disagreed about one subtree
        # and the one that answers "what does this hold" was the wrong one. Found
        # live on caniuse -- the site #37 used to justify SH1 -- where a browser
        # support column read as "Safari" while it renders six version verdicts.
        shq = await browser.new_page(viewport={"width": 1000, "height": 700})
        await shq.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await shq.goto("about:blank")
        await shq.set_content(
            "<!doctype html><meta charset=utf-8><body>"
            "<div id=col><span>Safari</span></div>"
            "<script>"
            "const h=document.getElementById('col');"
            "const r=h.attachShadow({mode:'open'});"
            "r.innerHTML='<i>3.1 - 13.1 : Not supported</i><i>16.0 : Supported</i>';"
            "</script></body>")
        await shq.wait_for_timeout(120)
        rq = await shq.evaluate(
            "(function(){ " + QUERY + "; return _queryElementsPage('#col', "
            + json.dumps({"includeText": True}) + "); })()")
        txt = (rq["rows"][0].get("text") or "") if rq.get("rows") else ""
        check("Q9 include_text reads a host's SHADOW content, not just its light DOM",
              "16.0" in txt and "Supported" in txt, f"text={txt!r}")
        # THE CONTROL: an ordinary element is still read by innerText, which is what
        # keeps CSS-aware line breaking for the 99% case. The deep walk is a
        # fallback for what innerText cannot see, never a replacement (#29).
        rq = await shq.evaluate(
            "(function(){ " + QUERY + "; return _queryElementsPage('span', "
            + json.dumps({"includeText": True}) + "); })()")
        t2 = (rq["rows"][0].get("text") or "") if rq.get("rows") else ""
        check("Q9b CONTROL: a plain element's text is unchanged",
              t2 == "Safari", f"text={t2!r}")
        await shq.close()

        # ---- QB1-QB1d: PRESENT-AND-EMPTY IS NOT ABSENT.
        # `getAttribute` returns null for a missing attribute and "" for one present
        # with no value, and the attribute reader collapsed both into silence — so
        # asking for an attribute an element HAS printed nothing, which reads as a
        # negative. That is every HTML boolean (disabled/checked/selected/readonly/
        # required/multiple/hidden/open/...), because HTML serialises them as the bare
        # name. Measured live on Bootstrap's Disabled-forms example: `disabled` on the
        # checkbox that provably carries it returned nothing while `type` and `id`
        # printed normally, and a live agent read that as "no control carries its own
        # disabled attribute". QB1c is the other direction — an element WITHOUT the
        # attribute must still print nothing, or the fix has just inverted the lie.
        # A SEPARATE PAGE, not the shared fixture above: #14's lesson that adding to a
        # global fixture silently captures unrelated checks.
        qb = await browser.new_page(viewport={"width": 1280, "height": 900})
        await qb.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await qb.goto("about:blank")
        await qb.set_content(
            "<main>"
            "<input id=a type=text disabled>"
            "<input id=b type=checkbox checked>"
            "<input id=c type=text>"
            "<img id=d src='data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==' alt=''>"
            "<img id=e src='data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==' alt='A chart'>"
            "</main>")
        await qb.wait_for_timeout(150)

        async def qbq(sel, **kw):
            return await qb.evaluate(
                "(function(){ " + QUERY + "; return _queryElementsPage("
                + json.dumps(sel) + ", " + json.dumps(kw) + "); })()")

        r = await qbq("#a", attributes=["disabled", "type"], include_text=False)
        _at = (r["rows"][0].get("attrs") or {}) if r.get("rows") else {}
        check("QB1 a boolean attribute the element HAS is reported, not silently dropped",
              "disabled" in _at and _at.get("type") == "text", f"attrs={_at}")

        r = await qbq("#b", attributes=["checked"], include_text=False)
        _at = (r["rows"][0].get("attrs") or {}) if r.get("rows") else {}
        check("QB1b ...and the same for `checked`, the other most-asked boolean",
              "checked" in _at, f"attrs={_at}")

        r = await qbq("#c", attributes=["disabled"], include_text=False)
        _at = (r["rows"][0].get("attrs") or {}) if r.get("rows") else {}
        check("QB1c CONTROL: an element WITHOUT the attribute still reports nothing",
              "disabled" not in _at, f"attrs={_at}")

        # alt="" is the page DECLARING an image decorative. Collapsing it into "no alt"
        # erases the distinction the caller asked about, and it is not a boolean.
        r = await qbq("#d", attributes=["alt"], include_text=False)
        _d = (r["rows"][0].get("attrs") or {}) if r.get("rows") else {}
        r = await qbq("#e", attributes=["alt"], include_text=False)
        _e = (r["rows"][0].get("attrs") or {}) if r.get("rows") else {}
        check("QB1d an explicitly EMPTY alt (declared decorative) is distinguishable "
              "from a described image",
              "alt" in _d and _d.get("alt") == "" and _e.get("alt") == "A chart",
              f"decorative={_d} described={_e}")
        await qb.close()

        # Q8/Q8b: A RENDERED COUNT IS THE WRONG ANSWER when the page declares more.
        # Live defect: a record created seconds earlier was reported as absent because
        # the table showed "1 to 25 of 39" and the row was on page 2. ARIA declares this
        # (aria-rowcount / aria-setsize) and nothing else is read — no pagination control
        # is detected and no "Showing N of M" text is parsed, because those are a guess
        # and a wordlist. Q8b is the control: a table declaring nothing must NOT acquire
        # a warning, or every ordinary count grows a caveat that means nothing.
        await qp.goto("about:blank")
        await qp.set_content(
            "<table role='grid' aria-rowcount='39'><tbody>"
            + "".join(f"<tr role='row'><td>Row {i}</td></tr>" for i in range(4))
            + "</tbody></table>")
        await qp.wait_for_timeout(120)
        r = await query("tr[role=row]")
        check("Q8 a grid declaring aria-rowcount reports the declared total, not just "
              "what is rendered",
              r.get("total") == 4 and r.get("declaredTotal") == 39
              and r.get("declaredVia") == "aria-rowcount",
              f"total={r.get('total')} declared={r.get('declaredTotal')}")

        await qp.set_content(
            "<table><tbody>" + "".join(f"<tr><td>Row {i}</td></tr>" for i in range(4))
            + "</tbody></table>")
        await qp.wait_for_timeout(120)
        r = await query("tr")
        check("Q8b ...and a table that declares nothing gets no warning",
              r.get("total") == 4 and not r.get("declaredTotal"),
              f"total={r.get('total')} declared={r.get('declaredTotal')}")
        await qp.close()

        # ---- W27-W27c: <fieldset disabled> disables its DESCENDANTS.
        # `el.disabled` is the IDL reflection of the element's OWN attribute; HTML's
        # "actually disabled" state also covers every descendant of a disabled fieldset,
        # and `:disabled` is the selector implementing it. Found on Bootstrap's own
        # Disabled-forms example: of four controls inside one, `el.disabled` was true for
        # ONE — the checkbox with its own attribute — while the text input, the select
        # and THE SUBMIT BUTTON were all presented as live. The legend makes absence
        # load-bearing ("(disabled) — inert; clicking does nothing right now"), so an
        # agent had every reason to fill and submit a form where nothing lands.
        # W27c is the control: enabling the fieldset must clear every flag, or the rule
        # is just "always disabled" and means nothing.
        dp2 = await browser.new_page(viewport={"width": 1280, "height": 900})
        await dp2.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await dp2.goto("about:blank")
        FS = ("<form><fieldset {D}><legend>Group</legend>"
              "<label for=t>Text</label><input id=t>"
              "<label for=s>Pick</label><select id=s><option>One</option></select>"
              "<button type=submit>Send</button></fieldset></form>"
              "<label for=free>Outside</label><input id=free>")
        await dp2.set_content(FS.replace("{D}", "disabled"))
        await dp2.wait_for_timeout(140)
        off = str(await dp2.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false,null,'compact',false,false,'flat'); })()"))
        rows = {ln.split('|')[1].strip().split(' ')[0]: ln
                for ln in off.splitlines() if ln.startswith("ref_")}
        _txt = next((l for l in off.splitlines() if 'name="Text"' in l), "")
        _sub = next((l for l in off.splitlines() if '"Send"' in l), "")
        _out = next((l for l in off.splitlines() if 'name="Outside"' in l), "")
        check("W27 a control inside <fieldset disabled> is flagged (disabled), not "
              "presented as live",
              "(disabled)" in _txt, f"row={_txt.strip()[:80]}")
        check("W27b ...including the SUBMIT button, which is the one that costs most",
              "(disabled)" in _sub, f"row={_sub.strip()[:80]}")
        check("W27c ...while a control OUTSIDE the fieldset is not flagged",
              bool(_out) and "(disabled)" not in _out, f"row={_out.strip()[:80]}")

        # THE OTHER DIRECTION. A rule that flags everything is indistinguishable from
        # one that works, so the same markup with the fieldset ENABLED must be clean.
        await dp2.set_content(FS.replace(" {D}", ""))
        await dp2.wait_for_timeout(140)
        on = str(await dp2.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false,null,'compact',false,false,'flat'); })()"))
        check("W27d ...and with the fieldset enabled, nothing is flagged at all",
              "(disabled)" not in on, f"flags={on.count('(disabled)')}")
        await dp2.close()

        # ---- W28-W28d: READ-ONLY IS THE THIRD DECLARED WRITABILITY STATE, and it
        # was the one the listing never printed. It is NOT the same as disabled: a
        # readonly field still submits, still focuses, and its contents are real
        # contents — so an agent told only "(disabled) or nothing" cannot tell a
        # field it may read from one it may not. Found in the 10-task eval, where
        # the question "disabled or read-only?" could be half-answered from the
        # listing and needed query_elements for the rest.
        dp3 = await browser.new_page(viewport={"width": 1280, "height": 900})
        await dp3.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await dp3.goto("about:blank")
        await dp3.set_content(
            "<form>"
            "<label for=r>Locked</label><input id=r readonly value='kept text'>"
            "<label for=d>Off</label><input id=d disabled>"
            "<label for=n>Open</label><input id=n>"
            "<label for=a>Widget</label><div id=a role='textbox' aria-readonly='true'>x</div>"
            "</form>")
        await dp3.wait_for_timeout(140)
        ro = str(await dp3.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false,null,'compact',false,false,'flat'); })()"))
        _lock = next((l for l in ro.splitlines() if 'name="Locked"' in l), "")
        _off = next((l for l in ro.splitlines() if 'name="Off"' in l), "")
        _open = next((l for l in ro.splitlines() if 'name="Open"' in l), "")
        _wid = next((l for l in ro.splitlines() if 'name="Widget"' in l), "")
        check("W28 a readonly input is flagged (read-only)",
              "(read-only)" in _lock, f"row={_lock.strip()[:90]}")
        check("W28b ...and keeps its value, because readonly contents are real contents",
              "kept text" in _lock, f"row={_lock.strip()[:90]}")
        # A disabled field cannot be written EITHER, so printing both would read as
        # two separate obstacles when there is one.
        check("W28c a DISABLED field says (disabled) and not also (read-only)",
              "(disabled)" in _off and "(read-only)" not in _off, f"row={_off.strip()[:90]}")
        check("W28d a writable field is flagged neither (the negative control)",
              bool(_open) and "(read-only)" not in _open and "(disabled)" not in _open,
              f"row={_open.strip()[:90]}")
        check("W28e aria-readonly on a custom widget counts too",
              "(read-only)" in _wid, f"row={_wid.strip()[:90]}")
        check("W28f the legend names the notation, since it appears",
              "(read-only) —" in ro, "legend line absent")
        await dp3.close()

        # W28g: FOLDING MUST NOT DELETE THE STATE EITHER. Found live, immediately
        # after shipping the marker: identical sibling inputs fold, and the member
        # format carried (disabled) but not (read-only), so the listing read
        # `19:"Disabled input"(disabled) 21:"Readonly input"` and the second field
        # was indistinguishable from a writable one — while the legend, gated on the
        # flag being SET rather than PRINTED, still documented the notation.
        dp4 = await browser.new_page(viewport={"width": 1280, "height": 900})
        await dp4.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await dp4.goto("about:blank")
        await dp4.set_content(
            "<form>"
            "<label for=f1>A</label><input id=f1>"
            "<label for=f2>B</label><input id=f2 readonly value='v'>"
            "<label for=f3>C</label><input id=f3>"
            "<label for=f4>D</label><input id=f4>"
            "</form>")
        await dp4.wait_for_timeout(140)
        fold = str(await dp4.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false,null,'compact',false,false,'flat'); })()"))
        _line = next((l for l in fold.splitlines() if '"B"' in l), "")
        check("W28g a folded readonly member keeps its (read-only) flag",
              "(read-only)" in _line, f"line={_line.strip()[:140]}")
        await dp4.close()

        # ---- NP1-NP4: `name=` HAS THREE PROVENANCES AND THE ROW NAMED NONE.
        # It can be a real accessible name (title/alt, or a submit/reset input's
        # VALUE per HTML-AAM), or the HTML `name` attribute, which is not an
        # AccName source at all (#37) — it is the key the form posts under.
        # Measured live: <input type=reset name=submitbutton value=cancel> listed
        # as name="cancel" (correct — the value IS the name), indistinguishable
        # from the name-attribute fallback one row above, which cost an agent
        # three calls to disambiguate.
        np = await browser.new_page(viewport={"width": 1280, "height": 900})
        await np.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await np.goto("about:blank")
        await np.set_content(
            "<form>"
            "<input type=reset name=submitbutton value=cancel>"      # value IS the name
            "<input type=text name=username>"                        # name ATTRIBUTE fallback
            "<label for=lbl>Real Label</label><input id=lbl name=ignored>"  # a real label wins
            "</form>")
        await np.wait_for_timeout(140)
        npo = str(await np.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false,null,'compact',false,false,'flat'); })()"))
        _rst = next((l for l in npo.splitlines() if '"cancel"' in l), "")
        _usr = next((l for l in npo.splitlines() if '"username"' in l), "")
        _lbl = next((l for l in npo.splitlines() if '"Real Label"' in l), "")
        check("NP1 a name from the HTML name attribute is ATTRIBUTED as such",
              "(post-key)" in _usr, f"row={_usr.strip()[:120]}")
        # THE CONTROL THAT MAKES IT MEAN SOMETHING. A reset input's value IS its
        # accessible name per HTML-AAM, so it must NOT carry the marker — otherwise
        # the marker says nothing and every form row wears it.
        check("NP2 a reset input's VALUE is a real accessible name, so it is NOT marked",
              bool(_rst) and "(post-key)" not in _rst, f"row={_rst.strip()[:120]}")
        check("NP3 a properly labelled field is not marked either",
              bool(_lbl) and "(post-key)" not in _lbl, f"row={_lbl.strip()[:120]}")
        check("NP4 ...and the real label still wins over the name attribute",
              'name="Real Label"' in _lbl, f"row={_lbl.strip()[:120]}")
        check("NP4b the legend names the notation, since it appears",
              "(post-key) —" in npo, "legend line absent")
        await np.close()

        # NP5: FOLDING MUST NOT DELETE IT — third notation to need this rule, after
        # (read-only) and the state flags before it. Found live on eviltester, where
        # `10x input ... 1794:"username" 1798:"password"` carried POST keys as labels
        # with nothing saying so, while the loose rows above them were marked.
        np2 = await browser.new_page(viewport={"width": 1280, "height": 900})
        await np2.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await np2.goto("about:blank")
        await np2.set_content(
            "<form>" + "".join(f"<input type=text name=f{i}>" for i in range(6))
            + "<input type=reset name=submitbutton value=cancel>"
            + "<label for=L2>Proper Label</label><input id=L2 name=ignored></form>")
        await np2.wait_for_timeout(140)
        npf = str(await np2.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false,null,'compact',false,false,'flat'); })()"))
        _fold = next((l for l in npf.splitlines() if "\u00d7 input" in l), "")
        check("NP5 a folded POST-key member keeps its (post-key) marker",
              '"f0"(post-key)' in _fold, f"fold={_fold.strip()[:160]}")
        # The two controls that make the marker mean something, INSIDE the fold.
        check("NP5b ...while a folded reset keeps its VALUE-derived name unmarked",
              '"cancel"(post-key)' not in _fold, f"fold={_fold.strip()[:160]}")
        check("NP5c ...and a folded labelled field is unmarked too",
              '"Proper Label"(post-key)' not in _fold, f"fold={_fold.strip()[:160]}")
        await np2.close()

        # ---- LG1/LG1b: a legend line must describe the listing it is attached to.
        # `activeHint` returns pressed/active/open/on as well as the four the line used
        # to enumerate, so on habr the ONLY state token in the body was `(active)` while
        # the legend documented four notations that appeared nowhere. #13's `section=`
        # defect in a second place. LG1b is the control: the line must still name the
        # ordinary tokens when those are what is present.
        lgp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await lgp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await lgp.goto("about:blank")
        await lgp.set_content("<main><button data-state='active'>Filter</button>"
                              "<button>Other</button></main>")
        await lgp.wait_for_timeout(120)
        _lg = str(await lgp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _line = next((l for l in _lg.splitlines() if "already active" in l), "")
        check("LG1 the state legend names the token actually present, not a fixed four",
              "(active)" in _line and "(checked)" not in _line, f"legend={_line.strip()[:80]}")

        await lgp.set_content("<main><a href=/a aria-current='page'>Home</a>"
                              "<input type=checkbox checked><a href=/b>Other</a></main>")
        await lgp.wait_for_timeout(120)
        _lg2 = str(await lgp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _line2 = next((l for l in _lg2.splitlines() if "already active" in l), "")
        check("LG1b ...and still names the ordinary tokens when those are the ones there",
              "(current)" in _line2 and "(checked)" in _line2 and "(active)" not in _line2,
              f"legend={_line2.strip()[:80]}")
        await lgp.close()

        # ---- AH1-AH3: the aria-hidden note must not PICK a cause.
        # Live on a real app it fired at 257 elements and concluded "Nothing here
        # indicates an open dialog, so this is most likely a CLOSED menu/panel" while
        # its own output listed an OPEN role=menu two rows below. Two bugs: dialogOpen
        # does not cover a menu, so the branch condition was wrong; and the note then
        # guessed. Same shape as #14's stale-ref message and #23's cross-extension one.
        # Pinned in BOTH directions, because a note that always claims an open popup
        # is as wrong as one that never does.
        AH_HIDDEN = ("<div aria-hidden='true'>"
                     "<button>Hidden alpha</button><button>Hidden beta</button>"
                     "<button>Hidden gamma</button><button>Hidden delta</button></div>")
        ahp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await ahp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await ahp.goto("about:blank")
        await ahp.set_content(
            "<main><button>Real one</button><button>Real two</button>"
            "<div role='menu'><div role='menuitem'>Add record</div>"
            "<div role='menuitem'>Add via CSV</div></div></main>" + AH_HIDDEN)
        await ahp.wait_for_timeout(150)
        with_menu = str(await ahp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("AH1 the note enumerates causes instead of selecting one",
              "most likely" not in with_menu and "(a)" in with_menu and "(b)" in with_menu,
              f"has_note={'aria-hidden' in with_menu} picks_one={'most likely' in with_menu}")
        check("AH2 ...and when an open menu IS listed, it says so",
              "open role=menu IS listed below" in with_menu,
              with_menu[with_menu.find("consistent with"):][:60] if "consistent with" in with_menu else "NOT NAMED")

        # AH5 — THE RECOVERY MUST MATCH THE DROP REASON. This sentence used to
        # offer `find()`, which is the recovery for the VIEWPORT-scoped omission
        # (#6 keeps offscreen controls in the structured set find searches) and
        # cannot work for THIS drop: an aria-hidden element is removed at
        # collection, so it is not in the set find searches at all.
        #
        # MEASURED LIVE in eval 6, on a hotel search whose whole widget sat
        # under an aria-hidden ancestor: read_page listed 11 elements and none
        # was the destination field; `find` on that field's EXACT placeholder
        # returned "No elements matched"; `query_elements("input")` returned it
        # and clicking its ref worked. An agent trusting the note would have
        # spent a call on a tool that cannot answer — #33's class, inside the
        # note written to end #33's class.
        check("AH5 the aria-hidden note points at query_elements, which reaches "
              "these, and says find() cannot — the recovery has to match the "
              "drop reason",
              "query_elements" in with_menu and "find() cannot" in with_menu,
              with_menu[with_menu.find("To REACH"):][:110] if "To REACH" in with_menu
              else "NO RECOVERY NAMED")
        check("AH5b ...and it still names the ledger, which is what answers "
              "WHICH elements were dropped rather than how to reach them",
              "ledger=true" in with_menu,
              "ledger named" if "ledger=true" in with_menu else "LEDGER DROPPED")
        # AH5c — AND IT MUST NOT PROMISE A REF IT CANNOT GIVE. The sentence
        # used to end "and its refs act normally". mmids are stamped by the
        # COLLECTOR (#32), so anything rendered SINCE the last read_page carries
        # none. Measured live in eval 7: an agent followed this exact sentence,
        # queried a suggestion button that had just appeared, got a ref-less
        # row, and spent a whole call running read_page purely to make the
        # collector stamp. #33's class, inside this note.
        check("AH5c ...and it does NOT promise that refs always work — it names "
              "the one case where they do not, and the one-call repair",
              "its refs act normally" not in with_menu
              and "rendered since does not" in with_menu
              and "re-query" in with_menu,
              with_menu[with_menu.find("To REACH"):][:230] if "To REACH" in with_menu
              else "NO RECOVERY NAMED")

        # ---- AH6/AH6b: THE SCOPED-EMPTY MESSAGE HAD ITS OWN COPY OF THE
        # CAUSE, AND IT PICKED ONE.
        # It said: aria-hidden is "usually a library marking the page inert
        # behind an OPEN menu or dialog somewhere else; close that and
        # re-read". MEASURED on a live hotel-booking SPA, reproduced in one
        # call by this very diagnostic: div.blockWrapper carries
        # aria-hidden="true" and holds the ENTIRE search widget, while the only
        # role=dialog on the page is NOT RENDERED. Nothing was open, nothing
        # could be closed, and three independent agents fell back to
        # screenshots and coordinate clicks. #33's remedy, applied to the one
        # message that fires when the page's own content has vanished.
        ahs = await browser.new_page(viewport={"width": 1280, "height": 900})
        await ahs.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await ahs.goto("about:blank")

        async def _scoped_empty(html, ref_of):
            await ahs.set_content(html)
            await ahs.wait_for_timeout(140)
            rows = await ahs.evaluate(
                "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
            m = next((e.get("mmid") for e in rows if e.get("tag") == ref_of), None)
            if m is None:   # the host itself is aria-hidden, so stamp via a read first
                m = await ahs.evaluate(
                    "(function(){ " + COLLECT + "; _collectInteractivePage(true);"
                    " var h=document.querySelector('#host');"
                    " return h && h.getAttribute('mmid'); })()")
            return str(await ahs.evaluate(
                "(m) => { " + COLLECT + "; return _collectInteractivePage(false, m); }", m))

        _NOPOP = ("<main><div id=host aria-hidden='true'>"
                  "<input placeholder='Where to?'><button>Search</button></div>"
                  "<div role=dialog style='display:none'>closed popover</div></main>")
        _POP = ("<main><div id=host aria-hidden='true'>"
                "<input placeholder='Where to?'><button>Search</button></div>"
                "<div role=dialog style='position:fixed;top:0;left:0;width:300px;"
                "height:200px;background:#fff'>I am open</div></main>")

        _out = await _scoped_empty(_NOPOP, "input")
        check("AH6 with NOTHING rendered as a dialog, the scoped-empty message "
              "does not tell you to close one, and names the route that works",
              "close that and re-read" not in _out
              and "NOTHING that looks like an open" in _out
              and "query_elements" in _out, _out[:260])

        _out2 = await _scoped_empty(_POP, "input")
        check("AH6b CONTROL: ...and when a dialog IS rendered it says so, so "
              "this did not simply delete the useful half",
              "IS rendered on this page" in _out2 and "dismiss that first" in _out2,
              _out2[:260])
        await ahs.close()

        # THE CONTROL. Same drops, no popup on the page: the note must still appear
        # and must NOT claim something is open.
        await ahp.set_content(
            "<main><button>Real one</button><button>Real two</button>"
            "<button>Real three</button></main>" + AH_HIDDEN)
        await ahp.wait_for_timeout(150)
        no_menu = str(await ahp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("AH3 ...and with no popup on the page it claims none, while still noting the drop",
              "aria-hidden" in no_menu and "IS listed below" not in no_menu
              and "most likely" not in no_menu,
              f"claims_open={'IS listed below' in no_menu} has_note={'aria-hidden' in no_menu}")

        # AH4: A MENUBAR IS NOT AN OPEN MENU. Its items are permanently in the tree, so
        # they are not evidence that anything is open. Measured on vscode.dev, where this
        # clause — added by the AH1/AH2 fix — read the title-bar menubar as an open menu
        # and told the agent to dismiss something on a page with nothing open. The note
        # exists to stop exactly that, so the regression was in its own fix.
        await ahp.set_content(
            "<main><div role='menubar'><div role='menuitem'>Application Menu</div></div>"
            "<button>Real one</button><button>Real two</button></main>" + AH_HIDDEN)
        await ahp.wait_for_timeout(150)
        menubar = str(await ahp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("AH4 a role=menubar's item is NOT reported as an open popup",
              "aria-hidden" in menubar and "IS listed below" not in menubar,
              f"claimed_open={'IS listed below' in menubar}")
        await ahp.close()

        # ---- NR1-NR1d: A NON-RENDERED NODE CONTRIBUTES NOTHING TO A NAME.
        # `innerText` is documented as "what is rendered" and everything here believed
        # it — but HTML defines the getter to fall back to textContent when the element
        # is NOT being rendered, so `_contentName` read a display:none child and got its
        # whole subtree. Measured on eBay: a nav <li> with a closed mega-menu panel
        # listed as `404:"Motors Expand: Motors Parts and accessoriesAll parts and
        # accessories…"` — 3,392 characters in one fold line, 26.3% of the listing,
        # describing a menu nobody can see. NR1c/NR1d are the controls in the other
        # direction (#15): a rule that drops all descendant text is indistinguishable
        # from one that works, and the sr-only pattern the collector depends on is
        # CLIPPED, not hidden, so it must survive.
        nrp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await nrp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await nrp.goto("about:blank")
        await nrp.set_content(
            "<main><ul>"
            "<li id=a onclick='void 0'><span>Motors</span>"
            "  <div style='display:none'><a href=/p>Car and truck parts</a>"
            "  <a href=/q>Wheels tires and parts</a></div></li>"
            "<li id=b onclick='void 0'><span>Fashion</span>"
            "  <div style='visibility:hidden'><a href=/r>Handbags</a></div></li>"
            "<li id=c onclick='void 0'><span>Deals</span> <span>today only</span></li>"
            "<li id=d onclick='void 0'><span>Help</span>"
            "  <span style='position:absolute;width:1px;height:1px;overflow:hidden;"
            "clip:rect(0 0 0 0)'>and contact</span></li>"
            "</ul></main>")
        await nrp.wait_for_timeout(150)
        nr = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("NR1 a display:none panel's text is not part of its container's name",
              "Car and truck parts" not in nr and "Motors" in nr,
              f"leaked={'Car and truck parts' in nr}")
        check("NR1b ...nor is a visibility:hidden one's",
              "Handbags" not in nr and "Fashion" in nr,
              f"leaked={'Handbags' in nr}")
        check("NR1c CONTROL: text from a RENDERED child is still part of the name",
              "today only" in nr, "the rendered sibling's text was dropped too")
        check("NR1d CONTROL: clipped sr-only text is rendered, so it still names",
              "and contact" in nr, "sr-only label lost")

        # NR2: STYLE AND SCRIPT TEXT IS NOT CONTENT. An SVG element has no innerText at
        # all, so the name path fell through to textContent and swallowed the inline
        # stylesheet. Measured on Grafana: `109:".cls-1{fill: currentColor;} AI &
        # machine learning"` in the slot the legend calls the element's IDENTITY.
        await nrp.set_content(
            "<main><a href=/ai id=z><svg width=16 height=16>"
            "<style>.cls-1{fill: currentColor;}</style><path d='M0 0h4v4H0z'/></svg>"
            "<span>AI and machine learning</span></a>"
            "<button>Run<script>var x=1;</script></button></main>")
        await nrp.wait_for_timeout(150)
        nr2 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("NR2 an inline <svg><style>'s CSS never lands in an accessible name",
              "cls-1" not in nr2 and "currentColor" not in nr2
              and "AI and machine learning" in nr2, f"leaked={'cls-1' in nr2}")
        check("NR2b ...and neither does <script> text",
              "var x=1" not in nr2 and "Run" in nr2, f"leaked={'var x=1' in nr2}")

        # NR2c IS THE ONLY REASON `_NAME_SKIP` EXISTS, and it was measured before it
        # was kept: ablating the tag list changes the corpus listing by ZERO bytes
        # (grafana byte-identical, 6771 both ways), because `<style>` and `<script>`
        # carry `display:none` from the UA stylesheet and the visibility test already
        # rejects them. What it covers is the case the corpus does not contain — a page
        # that RENDERS its own stylesheet, which CSS-teaching and live-editor pages do
        # with `style { display: block }`. There the visibility test says "rendered" and
        # is right, and the text still is not a name: per AccName, style and script
        # content is never a text alternative however it is painted. So the list stays
        # as a SPEC rule with a fixture, not as a list someone thought of — and #25's
        # warning applies in the usual direction: an ablation measures the code against
        # the sample, and this sample has no such page.
        await nrp.set_content(
            "<style>#vis style{display:block}</style>"
            "<main><a href=/x id=vis><style>.cls-1{fill:currentColor}</style>"
            "<span>Themes</span></a></main>")
        await nrp.wait_for_timeout(150)
        nr3 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("NR2c a RENDERED <style> is still not a name (the spec rule, not the "
              "visibility test)",
              "cls-1" not in nr3 and "Themes" in nr3, f"leaked={'cls-1' in nr3}")
        # ---- NR3: A SLOTTED LABEL IS PART OF THE HOST'S NAME ----------------
        # `<my-btn>Sign in</my-btn>` printed `(unlabeled)`. A <slot> is
        # `display: contents`, which generates NO BOX, so `checkVisibility()`
        # returns false for it -- and `_namable` rejected it before
        # `_deepText`'s <slot> branch, which exists precisely to resolve
        # assignedNodes, could ever be reached from `_contentName`. The correct
        # handling was already in the file and structurally unreachable.
        #
        # Asking the BOX question of a boxless element answers the wrong
        # question, and it is NOT only slots: a `display:contents` wrapper
        # inside a button loses the button's name the same way, and that is
        # ordinary modern CSS. Found by comparing our names against Chrome's own
        # AX tree across 251 live sites; it fires on 0.154% of compared rows at
        # first paint and 0.432% AFTER an interaction -- 2.8x -- because design
        # systems render slotted controls when you open something.
        await nrp.set_content(
            "<main>"
            "<my-btn id=s1>Sign in</my-btn>"
            "<button id=s2><span style='display:contents'>Check out</span></button>"
            "<button id=s3><span style='display:contents;visibility:hidden'>Ghost</span>"
            "</button>"
            "</main>"
            "<script>customElements.define('my-btn', class extends HTMLElement {"
            "  connectedCallback(){ const r=this.attachShadow({mode:'open'});"
            "  r.innerHTML='<button><slot></slot></button>'; } });</script>")
        await nrp.wait_for_timeout(200)
        nr4 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        # ASSERT ON THE NAME, NOT ON THE STRING ANYWHERE. The first version of
        # these two checked `"Sign in" in nr4` and PASSED against the pre-fix
        # collector -- because the text is still reachable through the `near=`
        # FALLBACK: `ref_5 | button (unlabeled) near="Sign in"`. The string was
        # present by a different mechanism, which is how a fixture proves
        # nothing while looking right.
        #
        # THE SECOND VERSION WAS ALSO VACUOUS: asserting the QUOTED `"Sign in"`
        # still matched, because `near="Sign in"` contains that substring. The
        # same fallback defeated two successive assertions. What distinguishes
        # the arms is the ROW SHAPE -- pre-fix `button (unlabeled) near="Sign
        # in"`, post-fix `button "Sign in"` -- so that is what is asserted.
        # Measured by dumping both arms rather than reasoning about why it
        # passed.
        # Hoisted out of the f-strings below: a backslash in an f-string
        # EXPRESSION is a SyntaxError before 3.12 and pyproject.toml advertises
        # >=3.10. C45 caught this on its own author, hours after being added.
        _nr3_slot = 'button "Sign in"' in nr4
        _nr3_disp = 'button "Check out"' in nr4
        check("NR3 a label arriving through a <slot> NAMES its host — a slot is "
              "display:contents, so the BOX test rejected it before the slot "
              "branch that exists to resolve it could run",
              _nr3_slot, f"named={_nr3_slot}")
        check("NR3b ...and so does a display:contents wrapper, which is ordinary "
              "modern CSS and not a web-component special case",
              _nr3_disp, f"named={_nr3_disp}")
        # THE CONTROL. `visibility` IS inherited and does hide the children, so
        # the fix must keep asking it -- otherwise "stop testing visibility at
        # all" would pass NR3 and NR3b while undoing #37's NR1b.
        check("NR3c CONTROL: a visibility:hidden display:contents wrapper still "
              "contributes NOTHING — the fix exempts the box test, not the "
              "visibility test",
              "Ghost" not in nr4, f"leaked={'Ghost' in nr4}")

        # ---- QT1: A LABEL CONTAINING A DOUBLE QUOTE MUST PARSE BACK ---------
        # The bare-text identity was the ONLY one emitted by raw interpolation
        # while `name=`, `value=`, `near=`, `href=` and the rest all go through
        # JSON.stringify. So a label containing a double quote produced a row a
        # reader cannot parse back: the first quoted run ends at the label's OWN
        # quote and the rest of the name is dropped in silence.
        #
        # IT IS AN i18n DEFECT, which is the part nobody predicted. It
        # concentrates in HEBREW, where the gershayim in an abbreviation is a
        # plain ASCII `"` -- standard orthography, not an edge case. Measured
        # over 85 live sites and 34,534 printed rows: 264 unparseable, 99.6% of
        # the bare rows containing the character, and ONE site carried 202 of
        # them (9.9% of its rows).
        #
        # QT1b IS THE CONTROL AND IT IS WHAT MAKES THIS A DEFECT IN THE EMISSION
        # PATH rather than a fact about the character: the same quote on the
        # `name=` path parsed back correctly 246/246 live, and must keep doing so.
        await nrp.set_content(
            "<main>"
            "<button id=q1>\u05e0\u05d3\u05dc\"\u05df</button>"
            "<button id=q2 aria-label='\u05e8\u05d4\"\u05de Netanyahu'>x</button>"
            "<button id=q3>plain label</button>"
            "</main>")
        await nrp.wait_for_timeout(150)
        nr6 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        import json as _json
        _want_bare = _json.dumps("\u05e0\u05d3\u05dc\"\u05df", ensure_ascii=False)
        _want_attr = _json.dumps("\u05e8\u05d4\"\u05de Netanyahu", ensure_ascii=False)
        check("QT1 a bare-text identity containing a double quote is emitted "
              "ESCAPED, so the row can be parsed back — it was the only identity "
              "field using raw interpolation",
              _want_bare in nr6, f"escaped={_want_bare in nr6}")
        check("QT1b CONTROL: the same character on the name= path was already "
              "correct and still is — that control is what makes this a defect "
              "in the emission path, not a fact about the character",
              _want_attr in nr6, f"name= escaped={_want_attr in nr6}")
        _qt1c = '"plain label"' in nr6
        check("QT1c CONTROL: a label with no quote in it is unchanged, so this "
              "costs nothing on any ordinary row",
              _qt1c, f"plain={_qt1c}")

        # ---- TA2: `alt` OUTRANKS `title` ON THE SAME ELEMENT -----------------
        # `accessibleName` read `(title || alt)`. HTML-AAM maps `alt` to AccName
        # 1.2's step 2E (host-language label) and `title` to 2I (tooltip), and
        # 2I's own note says a tooltip is used "only if nothing else, including
        # subtree content, has provided results". Reading them the other way
        # round named 21 oebb images after the PHOTOGRAPHER'S COPYRIGHT CREDIT
        # rather than after the alt text describing the photo.
        #
        # ONLY THE UNAMBIGUOUS HALF is fixed and pinned here: a pair on ONE
        # element. A title beating name-from-content is measured (283 rows) and
        # deliberately left alone, because there Chrome's spec-correct answer is
        # often the less useful string.
        await nrp.set_content(
            "<main>"
            "<a href=/p><img id=t1 title='(c) Harald Eisenberger' "
            "alt='Skiers at Salzburg station'></a>"
            "<a href=/q><img id=t2 title='Only a tooltip'></a>"
            "</main>")
        await nrp.wait_for_timeout(150)
        nr5 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("TA2 with BOTH on one element, `alt` wins over `title` — a tooltip "
              "is step 2I and a host-language label is 2E",
              "Skiers at Salzburg station" in nr5
              and "Harald Eisenberger" not in nr5,
              f"alt={'Skiers at Salzburg station' in nr5} "
              f"title={'Harald Eisenberger' in nr5}")
        # Without it, "never read title" would pass TA2 while deleting the
        # fallback #37 added for an icon control that declares nothing else.
        check("TA2b CONTROL: with no alt, `title` is still used",
              "Only a tooltip" in nr5, f"present={'Only a tooltip' in nr5}")

        # ---- LB: A WRAPPING <label>'S NAME WAS COMPUTED ON A DETACHED CLONE --
        # The clone exists to implement AccName's "the labelled control's own
        # subtree is not traversed". But `_contentName` applies `_namable` to
        # every element child, and `_namable` asks `checkVisibility()` -- which
        # a DETACHED node fails, because it has no box. MEASURED on a clone:
        # `checkVisibility({visibilityProperty:true})` is FALSE for a plainly
        # visible <span> and `getComputedStyle(n).display` comes back "".
        #
        # So only the label's DIRECT TEXT NODES survived, and
        # `<label><input><span>Text</span></label>` -- the ordinary way to style
        # a radio or checkbox label -- resolved to '' and fell through to the
        # HTML `name` attribute, which is the POST KEY. On a radio GROUP every
        # member shares that attribute, so twelve radios printed the identical
        # `name="icon-family-tTQcQzZF" (post-key)` and Yokohama's search box
        # printed `name="q"` where the page declares サイト内検索.
        #
        # Found by comparing our names against Chrome's own AX tree, which
        # reports `nameFrom=relatedElement` for exactly these -- i.e. Chrome read
        # the <label> we could not. Excluding the control by IDENTITY on the
        # LIVE tree is what the spec rule says, and it keeps `_namable` asking
        # its real question of real nodes.
        await nrp.set_content(
            "<style>.srhide{display:none}</style><main>"
            "<label><input type=radio name=lang value=th id=la>"
            "<span>Thai language</span></label>"
            "<label><input type=radio name=lang2 value=en id=lb>English direct</label>"
            "<label for=lc><span>For-label span</span></label>"
            "<input type=radio name=lang3 id=lc>"
            "<input type=text name=plain_post_key id=ld>"
            "<label><span>Country</span><select id=le>"
            "<option>France</option><option>Spain</option></select></label>"
            "<label><input type=checkbox id=lg><span>Visible part</span>"
            "<span class=srhide>HIDDEN MEGA MENU</span></label>"
            "<label for=lh>Shown label<span class=srhide>HIDDEN FOR-LABEL</span></label>"
            "<input type=checkbox id=lh>"
            "<label><span id=li1 tabindex=0>$0.00 - 499.99</span>"
            "<span id=li2 tabindex=0>28 products</span></label>"
            "</main>")
        await nrp.wait_for_timeout(150)
        nr7 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        # ASSERT OVER THE PARSED `name=` SLOT, NOT OVER THE WHOLE STRING. #93
        # records three vacuous fixtures in one sitting, every one defeated by
        # the words surviving elsewhere in the listing -- and this fixture
        # reproduces that live: PRE-fix the unnamed checkbox picks up
        # `near="CountryFranceSpain"`, so a substring test for the label text
        # would match for a reason that is not the name.
        _lb_names = set(re.findall(r'name="((?:[^"\\]|\\.)*)"', nr7))
        check("LB1 a wrapping <label> whose text is inside an ELEMENT child "
              "names its control — the clone made every element child fail the "
              "box test, so only direct text nodes survived and the row fell "
              "through to the HTML name attribute (the POST KEY)",
              "Thai language" in _lb_names and "lang" not in _lb_names,
              f"names={sorted(_lb_names)}")
        # The exclusion is the whole reason the clone existed. On the live tree
        # it has to be done by identity, and if it is not, a <select> inside a
        # wrapping label eats its own option list into the label's name.
        _lb_bad = [n for n in _lb_names if n.startswith("Country") and n != "Country"]
        check("LB2 ...and the control's OWN subtree is still excluded — "
              "`<label><span>Country</span><select>France…</select></label>` is "
              "`Country`, never `Country France Spain`",
              "Country" in _lb_names and not _lb_bad, f"bad={_lb_bad}")
        # COMPOUND, because the obvious form is vacuous: asserting only that the
        # hidden text is absent PASSES PRE-FIX, where the whole label resolved
        # to ''. What separates the arms is that the visible half arrives AND
        # the hidden half does not. This is a second assertion of the fix, not
        # a control -- LB3b below is the control for the same property.
        check("LB3 #37's eBay guard survives the move to the live tree — a "
              "display:none child inside the label contributes NOTHING while "
              "the visible part is named",
              "Visible part" in _lb_names and "HIDDEN MEGA MENU" not in nr7,
              f"visible={'Visible part' in _lb_names} "
              f"leaked={'HIDDEN MEGA MENU' in nr7}")
        # THE CONTROL for the same property, on the branch the change does not
        # touch: a `label[for]` with a display:none child was already correct
        # and must stay correct, so "stop testing visibility" fails here in BOTH
        # arms while LB3 alone could not tell that apart.
        check("LB3b CONTROL: a `label[for]` with a display:none child names the "
              "control from the visible text only — true in both arms, so "
              "'ignore visibility' cannot pass it",
              "Shown label" in _lb_names and "HIDDEN FOR-LABEL" not in nr7,
              f"shown={'Shown label' in _lb_names} "
              f"leaked={'HIDDEN FOR-LABEL' in nr7}")
        # Without these three, "always prefer a wrapping label" and "never use
        # the name attribute" would both pass LB1 while changing unrelated rows.
        check("LB4 CONTROL: a `label[for]` is untouched — that branch never used "
              "the clone and must not start",
              "For-label span" in _lb_names, f"for={'For-label span' in _lb_names}")
        check("LB5 CONTROL: a control with NO label still falls through to the "
              "HTML name attribute, marked as the post key it is (#41)",
              "plain_post_key" in _lb_names and "(post-key)" in nr7,
              f"postkey={'plain_post_key' in _lb_names}")
        # #23's IKEA shape: two NON-labelable siblings inside one <label> must
        # not adopt it, or they swap names. The `_labelable || !_ownText` gate is
        # upstream of this change and must stay that way.
        _lb_swap = {"$0.00 - 499.99", "28 products"} & _lb_names
        check("LB6 CONTROL: #23's name-swap guard holds — two non-labelable "
              "spans with their own text do not adopt the wrapping label",
              not _lb_swap, f"adopted={sorted(_lb_swap)}")

        # ---- LBY: aria-labelledby READ WITH `innerText`, WHICH AN SVG ELEMENT
        # DOES NOT HAVE ------------------------------------------------------
        # #37 established exactly this for `_contentName` -- "an SVG element has
        # no innerText at all, so the name path fell through to textContent and
        # swallowed the stylesheet" -- and fixed it THERE. The aria-labelledby
        # resolver is the same question in a second spelling (PRINCIPLES 17) and
        # was left behind: `(n.innerText || '')` on an SVG <desc> or <title> is
        # `undefined || ''`, so a name the page DECLARED resolved to nothing and
        # the row printed no identity at all -- the worst direction a name can
        # fail in. Measured on a live design system: 40 icon rows, every one of
        # them `<svg aria-labelledby><desc>`.
        #
        # `textContent` and NOT the composed walk, for the reason LBY2 pins:
        # AccName 1.2 step 2A excludes a hidden node UNLESS it is DIRECTLY
        # REFERENCED, and an aria-labelledby target is. `_namable` rejects an SVG
        # <desc> outright (`checkVisibility() === false`, measured), so the
        # composed walk cannot serve here. `textContent` is also what the two
        # existing non-HTML label readers in this file already use.
        await nrp.set_content(
            "<main>"
            "<a href=/a><svg id=sa width=24 height=24 viewBox='0 0 24 24' "
            "role=img aria-labelledby='d1'><desc id='d1'>handshake icon</desc>"
            "<path d='M1 1'/></svg></a>"
            "<button id=sb aria-labelledby='h1'>x</button>"
            "<span id=h1 hidden>Hidden name wins</span>"
            "<button id=sc aria-labelledby='v1'>y</button>"
            "<span id=v1>Visible target</span>"
            "</main>")
        await nrp.wait_for_timeout(150)
        nr8 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _lby_names = set(re.findall(r'name="((?:[^"\\]|\\.)*)"', nr8))
        check("LBY1 an aria-labelledby pointing at an SVG <desc> names the "
              "element — an SVG element has no innerText, so the declared name "
              "resolved to '' and the row printed no identity at all",
              "handshake icon" in _lby_names, f"names={sorted(_lby_names)}")
        # AccName 1.2 step 2A: a hidden node that is DIRECTLY REFERENCED is
        # still used. `innerText` falls back to textContent for a non-rendered
        # HTML element, which is why this already works -- so the fix must not
        # route the HTML branch through anything that applies a visibility test.
        check("LBY2 CONTROL: an aria-labelledby pointing at HIDDEN HTML text "
              "still resolves (AccName 2A: a directly-referenced node is used "
              "even when hidden)",
              "Hidden name wins" in _lby_names,
              f"hidden={'Hidden name wins' in _lby_names}")
        check("LBY3 CONTROL: an ordinary visible HTML target is unchanged",
              "Visible target" in _lby_names,
              f"visible={'Visible target' in _lby_names}")

        # ---- BR: A <br> RENDERS A LINE BREAK AND CONTRIBUTED NOTHING --------
        # `document.querySelector('br').innerText === ''` (measured), so
        # `_contentName` dropped it and the two runs either side FUSED. This is
        # #52's defect in a second function: #52 fixed `search_page`'s walk for
        # exactly this -- "<br> has no children, so walk() returned '' and add()
        # dropped it -- FUSING the lines" -- and `_contentName` has the
        # identical hole.
        #
        # The screen oracle settles it: the element's own innerText is
        # "3420 Walnut Street\nPhiladelphia, PA 19104-6206" and Chrome's
        # accessible name carries the separator; ours did not.
        await nrp.set_content(
            "<main>"
            "<a href=/1 id=br1>3420 Walnut Street<br>Philadelphia, PA 19104-6206</a>"
            "<a href=/2 id=br2><span>Save</span><span>changes</span></a>"
            "<a href=/3 id=br3>no break here</a>"
            "</main>")
        await nrp.wait_for_timeout(150)
        nr9 = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _br_ok = "3420 Walnut Street Philadelphia" in nr9
        _br_fused = "3420 Walnut StreetPhiladelphia" in nr9
        check("BR1 a <br> separates the text either side of it — its innerText "
              "is '' so it contributed nothing and the two lines fused into a "
              "string that is on no screen",
              _br_ok and not _br_fused, f"separated={_br_ok} fused={_br_fused}")
        # Without this, "insert a space between every element child" would pass
        # BR1 and undo #93's display-aware separator, which matched Chrome on
        # all four of its shapes and exists because an unconditional space
        # manufactures words the page never showed.
        check("BR2 CONTROL: adjacent INLINE spans still fuse — #93's "
              "display-aware rule is untouched, so `Save`+`changes` stays "
              "`Savechanges`, which is what the screen paints",
              "Savechanges" in nr9, f"fused={'Savechanges' in nr9}")
        _br_plain = '"no break here"' in nr9
        check("BR3 CONTROL: a link with no <br> is unchanged",
              _br_plain, f"plain={_br_plain}")

        await nrp.close()

        # ---- SH1/SH1b: A HOST'S CONTENT IS ITS SHADOW CONTENT. #29 taught the child
        # loop to cross a shadow boundary; the node being NAMED was never asked the same
        # question, so a host whose entire content lives in its shadow root came back
        # with no name at all. Measured on caniuse: every <ciu-version-support> cell
        # rendered "4 - 28 : Not supported" and listed as a bare
        # `ref_149 | ciu-version-support`, making the support matrix unreadable.
        # SH1b pins the other half: the name came from descendants, so it must be
        # flagged as such, or the tree prints it twice once the child row is kept.
        shp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await shp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await shp.goto("about:blank")
        await shp.set_content("<main><div id=host tabindex=0></div></main>")
        await shp.evaluate(
            "(function(){ const h = document.getElementById('host');"
            " const r = h.attachShadow({mode:'open'});"
            " r.innerHTML = '<div>4 - 28 : Not supported</div>'; })()")
        await shp.wait_for_timeout(150)
        sh = str(await shp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("SH1 a shadow host is named by the content it renders",
              "4 - 28 : Not supported" in sh, f"listing={sh[-200:]}")
        # ...and it is not then printed TWICE. When the shadow child is interactive in
        # its own right both are entries naming the same thing; whether the collapse
        # merges them or only one is collected, the reader must see the identity once.
        await shp.set_content("<main><div id=host2 tabindex=0></div></main>")
        await shp.evaluate(
            "(function(){ const h = document.getElementById('host2');"
            " const r = h.attachShadow({mode:'open'});"
            " r.innerHTML = '<div tabindex=0>4 - 28 : Not supported</div>'; })()")
        await shp.wait_for_timeout(150)
        sh2 = str(await shp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _n = sum(1 for l in sh2.splitlines()
                 if "|" in l and "4 - 28 : Not supported" in l)
        check("SH1b ...and the host and its shadow child do not print it twice",
              _n == 1, f"rows_naming_it={_n}")
        await shp.close()

        # ---- TA1/TA1b: `title` IS AN ACCNAME SOURCE; THE HTML `name` ATTRIBUTE IS NOT.
        # `name` is the key the form posts under, and ordering it first meant a field
        # that DECLARES its label lost it to an ASCII identifier. Measured on Naver:
        # `<input name="query" title="검색어…">` listed as name="query", so the only
        # label a Korean reader sees was replaced by a developer token. TA1b is the
        # control — with no title the wire key is still better than nothing.
        tap = await browser.new_page(viewport={"width": 1280, "height": 900})
        await tap.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await tap.goto("about:blank")
        await tap.set_content(
            "<main><form><input name='query' title='검색어'>"
            "<input name='user-name'>"
            "<select name='ver' title='Python version'>"
            "<option>3.14</option><option>3.13</option></select></form></main>")
        await tap.wait_for_timeout(150)
        ta = str(await tap.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("TA1 a declared title outranks the HTML name attribute",
              '"검색어"' in ta and 'name="query"' not in ta,
              f"row={next((l for l in ta.splitlines() if 'input' in l), '')[:90]}")
        check("TA1b CONTROL: with no title the name attribute is still used",
              "user-name" in ta, "the wire-key fallback was lost")
        check("TA1c a <select>'s own option text never suppresses its title",
              "Python version" in ta,
              f"row={next((l for l in ta.splitlines() if 'select' in l), '')[:90]}")
        await tap.close()

        # ---- UI1-UI1c: "ICON" IS A CLAIM, AND NOTHING TESTED IT. The one row that
        # prints no identity said `(unlabeled-icon)`, asserting a shape that was never
        # checked — and three reviewers found it wrong on three pages (a decorative
        # logo, an EMPTY 1280x1600 toast container, 4px splitter hairlines). Whether an
        # element renders graphics IS checkable, so the marker now states only what is
        # known. UI1c pins the legend to the token actually emitted (#13).
        uip = await browser.new_page(viewport={"width": 1280, "height": 900})
        await uip.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await uip.goto("about:blank")
        await uip.set_content(
            "<main><button id=g style='width:32px;height:32px'>"
            "<svg width=16 height=16><path d='M0 0h4v4H0z'/></svg></button>"
            "<button id=e style='width:300px;height:60px'></button></main>")
        await uip.wait_for_timeout(150)
        ui = str(await uip.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _rows = [l for l in ui.splitlines() if "(unlabeled" in l and "|" in l]
        # OB1-OB6 — THE OBSERVE-TO-ACT GAP. We re-measure a ref at click time and
        # never asked whether what is THERE now is what the agent READ; the model
        # turn in between is ~3.6s (#38), the whole exposure window. The external
        # evidence is that all 10 browser agents one study evaluated were
        # vulnerable at a 100% trigger ratio (arXiv:2603.00476).
        #
        # THE CONTROLS ARE HALF THE POINT. A guard that fires on every reflow is
        # the noise #15 priced and #43 deleted `readyState` for, and three of the
        # six cases below are shapes that MUST stay silent — the ref follows the
        # record, so a page moving under it is not a hazard.
        _OB = [
            ("OB1 a label that flips in place is reported — the agent read Save "
             "and would publish",
             "<main><button id=t style='width:120px;height:30px'>Save</button></main>",
             "document.getElementById('t').textContent='Publish';", True, "name"),
            ("OB2 a re-sort that REUSES nodes is reported — the row moved under "
             "the button, so the ref resolves to a different record (#72's hazard "
             "one layer over)",
             "<main><table><tbody>"
             "<tr><td>INV-1</td><td><button id=t style='width:90px;height:30px'>Delete</button></td></tr>"
             "<tr><td>INV-2</td><td><button style='width:90px;height:30px'>Delete</button></td></tr>"
             "</tbody></table></main>",
             "const c=document.querySelectorAll('td:first-child');"
             "const a=c[0].textContent;c[0].textContent=c[1].textContent;c[1].textContent=a;",
             True, "rec"),
            ("OB3 a control that became disabled is reported", 
             "<main><button id=t style='width:120px;height:30px'>Save</button></main>",
             "document.getElementById('t').disabled=true;", True, "dis"),
            ("OB4 CONTROL: a settled page says nothing — without this, 'always "
             "report' would pass OB1-OB3 and the note would mean nothing",
             "<main><button id=t style='width:120px;height:30px'>Save</button></main>",
             "", False, None),
            ("OB5 CONTROL: a banner pushing the whole page down says nothing — "
             "the ref follows the element, so a layout shift is not a hazard",
             "<main><button id=t style='width:120px;height:30px'>Save</button></main>",
             "const b=document.createElement('div');b.style.height='80px';"
             "b.textContent='cookies';document.body.insertBefore(b,document.body.firstChild);",
             False, None),
            ("OB6 CONTROL: a lazy image reflowing the column above says nothing",
             "<main><div id=ph style='height:10px'></div>"
             "<button id=t style='width:120px;height:30px'>Save</button></main>",
             "document.getElementById('ph').style.height='200px';", False, None),
        ]
        obp = await browser.new_page(viewport={"width": 900, "height": 700})
        await obp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        for _name, _html, _mut, _want, _field in _OB:
            await obp.goto("about:blank")
            await obp.set_content(
                "<!doctype html><meta charset=utf-8><body style='margin:0'>" + _html)
            await obp.wait_for_timeout(120)
            # The READ is what stamps; without it the comparison is UNKNOWN and
            # correctly claims nothing, which is why this line is not optional.
            await obp.evaluate(
                "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
            if _mut:
                await obp.evaluate("()=>{" + _mut + "}")
                await obp.wait_for_timeout(60)
            _r = await obp.evaluate(
                "(function(){ " + RECTP + "; return _rectForPage(\"#t\"); })()")
            _obs = (_r or {}).get("observed") or {}
            check(_name,
                  bool(_obs) == _want and (not _field or _field in _obs),
                  f"observed={sorted(_obs)} expected={'a diff' if _want else 'silence'}")
        # OB7 — UNKNOWN IS NOT A DIFF. Nothing is stamped until a read has run, so
        # the first action after a navigation must be silent rather than alarming.
        # Same rule #56's delivery probe needed (ID3).
        await obp.goto("about:blank")
        await obp.set_content("<!doctype html><meta charset=utf-8><body style='margin:0'>"
                              "<main><button id=t style='width:120px;height:30px'>Save</button></main>")
        await obp.wait_for_timeout(120)
        _r7 = await obp.evaluate(
            "(function(){ " + RECTP + "; return _rectForPage(\"#t\"); })()")
        check("OB7 with no read beforehand the answer is UNKNOWN and claims "
              "nothing — a first action after a navigation is silent",
              (_r7 or {}).get("observed") is None,
              f"observed={(_r7 or {}).get('observed')!r}")
        await obp.close()

        # UI2/UI2b — A CHOSEN NUMBER DELETED AN AUTHORED NAME. The CSS
        # ::before branch of synthLabel accepted a name only if it ran to 40
        # UTF-16 units or fewer. Measured on the pre-fix collector: a 39-unit
        # label is kept and a 48-unit one makes the button `(unlabeled)` with no
        # name at all, on a page whose author wrote a perfectly good label.
        # An icon-font ligature IS the label here (`content: "close"`), and a
        # `content` string has no descendants, so there is no container-vs-leaf
        # question behind the bound — unlike the other two bounds in that
        # function, which are left alone pending their own measurement. #24's
        # rule applies: a field bounded by human authorship needs no cap.
        _XL = "Download the signed quarterly statement as a PDF"
        assert len(_XL) > 40, "the fixture must exceed the OLD cutoff or it proves nothing"
        await uip.goto("about:blank")
        await uip.set_content(
            "<!doctype html><meta charset=utf-8><style>"
            "#s::before{content:'Close'} "
            f"#x::before{{content:'{_XL}'}} "
            "#pua::before{content:'\\e801'}"
            "</style><main>"
            "<button id=s style='width:40px;height:30px'></button>"
            "<button id=x style='width:40px;height:30px'></button>"
            "<button id=pua style='width:40px;height:30px'></button></main>")
        await uip.wait_for_timeout(150)
        _ui2 = await uip.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        _lab = {e.get("mmid"): (e.get("label") or "") for e in _ui2 if e.get("tag") == "button"}
        _vals = [v for v in _lab.values()]
        check("UI2 a long ::before label is kept — a length was deciding whether "
              "a control has a NAME, and the author had written one",
              _XL in _vals, f"labels={[v[:30] for v in _vals]}")
        check("UI2b CONTROL: a short ::before still names its control, and a "
              "PRIVATE-USE icon glyph still names nothing — the letter-or-digit "
              "test is a fact about the character, not a guess about length",
              # BY POSITION, NOT BY A COUNT OF EMPTIES. The first version
              # asserted "exactly one label is empty", which the PRE-FIX arm
              # breaks for a related reason (the long one is empty there too),
              # so it failed in both arms and was no control at all. Same lesson
              # OR2 taught an hour earlier: a control has to hold BY
              # CONSTRUCTION. The three buttons are short / long / private-use
              # glyph in document order.
              len(_vals) == 3 and _vals[0] == "Close" and _vals[2] == "",
              f"labels={[v[:30] for v in _vals]}")
        await uip.goto("about:blank")
        await uip.set_content(
            "<main><button id=g style='width:32px;height:32px'>"
            "<svg width=16 height=16><path d='M0 0h4v4H0z'/></svg></button>"
            "<button id=e style='width:300px;height:60px'></button></main>")
        await uip.wait_for_timeout(150)
        ui = str(await uip.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _rows = [l for l in ui.splitlines() if "(unlabeled" in l and "|" in l]
        check("UI1 a control that really renders a glyph is called an icon",
              any("(unlabeled-icon)" in l for l in _rows), f"rows={_rows}")
        check("UI1b ...and one that renders nothing is not",
              any(l.strip().endswith("(unlabeled)") or "(unlabeled)" in l for l in _rows)
              and sum("(unlabeled-icon)" in l for l in _rows) == 1, f"rows={_rows}")
        check("UI1c the legend names both tokens, because both appear",
              "- (unlabeled-icon)" in ui and "- (unlabeled) " in ui,
              f"icon_line={'- (unlabeled-icon)' in ui} plain_line={'- (unlabeled) ' in ui}")
        await uip.close()

        # ---- SV1-SV1c: AN SVG'S <title> IS ITS NAME, and only half of that had
        # shipped. The `wiredSvg` gate keeps a handler-bound <svg> precisely so a
        # hand-rolled sort arrow or close-X exists — its own comment names the
        # "<title>-named <svg>" case — and then the naming pass never ran for it,
        # because synthLabel is reached only for a/button/strong-role/in-modal/
        # disabled. So the row existed with NO identity at all and README said the
        # shape was "invisible to every tool", which was wrong in both directions:
        # inside a <button> the title resolved fine (SV1c), bare it did not (SV1).
        # SVG2 says the DIRECT <title> child provides the accessible name, so this
        # is a declaration, not a guess.
        #
        # NOT VACUOUS: SV1 fails against the pre-change collector, which lists the
        # wired svg as a bare `svg` row. Priced on 29 frozen sites before shipping:
        # median +0.00% listing chars, worst +0.69% on the one site where it names
        # five real controls.
        svp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await svp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await svp.goto("about:blank")
        await svp.set_content(
            "<main>"
            # the control IS the svg -- a wired, title-named glyph
            "<svg id=sort width=24 height=24 tabindex=0><title>Sort by date</title>"
            "<path d='M0 0h8v8H0z'/></svg>"
            # a <title> on a CHILD describes that child, never the whole drawing
            "<svg id=deep width=24 height=24 tabindex=0>"
            "<g><title>one bar of the chart</title><rect width=4 height=4/></g></svg>"
            # the long-working case: the same title inside a <button>
            "<button id=del style='width:32px;height:32px'>"
            "<svg width=16 height=16><title>Delete item</title>"
            "<path d='M0 0h4v4H0z'/></svg></button>"
            "</main>")
        await svp.wait_for_timeout(150)
        sv = str(await svp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("SV1 a wired <svg> is named by its own direct <title>",
              '"Sort by date"' in sv,
              f"rows={[l for l in sv.splitlines() if 'svg' in l]}")
        check("SV1b CONTROL: a <title> on a CHILD does not name the whole drawing",
              "one bar of the chart" not in sv,
              "a sub-element's description was hoisted into the identity slot")
        check("SV1c CONTROL: an icon button still takes the title (regression)",
              '"Delete item"' in sv,
              f"rows={[l for l in sv.splitlines() if 'button' in l]}")
        await svp.close()

        # ---- NB1-NB1c: `near=` FIRES WHERE IT IS NEEDED, NOT WHERE IT IS NOT.
        # The hint was computed for form fields only, so it reached rows that already
        # had a name and never the rows printed with no identity at all. And three
        # separate passes could hand the SAME string to several rows: on DataTables six
        # column headers each carried `near="Name Position Office Age Start date
        # Salary"` and six pager buttons each carried `near="<<<123456>>>"` — a roster
        # quoted next to labels that were already "1".."6".
        nbp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await nbp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await nbp.goto("about:blank")
        await nbp.set_content(
            "<main><h3>Billing</h3><button id=ic style='width:28px;height:28px'></button>"
            "<table><tr><th>Name</th><th>Office</th><th>Age</th></tr></table></main>")
        await nbp.wait_for_timeout(150)
        nb = str(await nbp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _icrow = next((l for l in nb.splitlines() if "(unlabeled" in l and "|" in l), "")
        check("NB1 an unnamed control gets the nearby-text hint",
              "near=" in _icrow, f"row={_icrow.strip()[:100]}")
        check("NB1b a hint shared by two or more NAMED rows is dropped from all of them",
              sum(1 for l in nb.splitlines() if 'near=' in l and '| th' in l) == 0,
              f"th_rows_with_near={[l.strip()[:70] for l in nb.splitlines() if 'near=' in l and '| th' in l]}")
        await nbp.close()

        # ---- NB2c/NB2d: `near=` MUST NOT SILENTLY REWRITE THE TEXT ------------
        # This path had `.replace(/\s*#\s*$/, '')` for the permalink anchor doc
        # generators append to headings — and the HEADING path had already deleted
        # that exact rule for the exact reason (W8: "a trailing '#' is NOT [an
        # unambiguous glyph]: it is part of the name in 'C#', 'F#', 'Issue #'"),
        # so the correct spelling was in the file 3,500 lines up. Measured live on a
        # mantine inline-edit field: the page's hint reads `Format: TEAM-####` and
        # `near=` printed `Format: TEAM-###`, one short, unmarked, while `help=` on
        # the SAME ROW had it right. An agent reading the format rule off `near=`
        # types a 3-digit code against a 4-digit pattern.
        hp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await hp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await hp.goto("about:blank")
        await hp.set_content(
            "<main><div>Format: TEAM-####</div><input id=h1 value='x'>"
            "<div>Working with C#</div><input id=h2 value='y'></main>")
        await hp.wait_for_timeout(150)
        hs = str(await hp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("NB2c `near=` keeps a trailing '#' that is part of the text",
              "TEAM-####" in hs and "TEAM-###\"" not in hs,
              f"rows={[l.strip()[:90] for l in hs.splitlines() if 'near=' in l]}")
        check("NB2d ...including a single one, as in a language name",
              "C#" in hs,
              f"rows={[l.strip()[:90] for l in hs.splitlines() if 'near=' in l]}")
        await hp.close()

        # ---- NB3-NB3c: A FIELD'S LABEL IS NOT ALWAYS A HEADING, AND THE HEADING
        # WALK HAD NO VISIBILITY TEST AT ALL.
        # Eval 6: the page renders «Направление» two lines above the destination
        # field, the input's accessible name is EMPTY, and its placeholder is
        # «Город, отель или аэропорт» -- so the one word the TASK ITSELF used was
        # unreachable by find, which is the first query any reader would try.
        # Measured across six real shapes: four already worked and the two misses
        # were both "the label is a preceding sibling of an ancestor 3+ levels up
        # and is a <div>, not an <h*>" -- the shape every grid-based form uses.
        # The same probe found W19's defect (#30) alive in the half W19 never
        # migrated: the heading walk read a display:none <h3>, and a heading
        # inside a hidden container, and `near=` counts as CONTENT coverage in
        # find's scorer -- so an invisible string carried a wrong element into
        # the CONFIDENT results. Both controls fail against the pre-fix walk.
        nbq = await browser.new_page(viewport={"width": 1280, "height": 900})
        await nbq.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await nbq.goto("about:blank")

        async def _near_of(html):
            await nbq.set_content("<main>" + html + "</main>")
            await nbq.wait_for_timeout(120)
            rows = await nbq.evaluate(
                "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
            r = next((e for e in rows if e.get("tag") == "input"), None)
            return (r or {}).get("near") or ""

        _n = await _near_of(
            "<div class=f><div class=head><span class=lbl>Napravlenie</span></div>"
            "<div class=body><div class=ctl><input placeholder='City, hotel or airport'>"
            "</div></div></div>")
        check("NB3 a label three containers above an unlabelled input is reachable "
              "as near=, not only when it is a heading",
              _n == "Napravlenie", f"near={_n!r}")

        _n = await _near_of(
            "<div class=row><div class=col><div class=lbl>Napravlenie</div></div>"
            "<div class=col><div class=cell><div class=inner>"
            "<input placeholder='City, hotel or airport'></div></div></div></div>")
        check("NB3b ...including across a grid column, which is how real forms "
              "put a label above its field",
              _n == "Napravlenie", f"near={_n!r}")

        _n = await _near_of(
            "<div class=f><h3 style='display:none'>GHOSTLABEL</h3>"
            "<div class=body><div class=x><input placeholder='City'></div></div></div>")
        check("NB3c CONTROL: a display:none heading contributes nothing -- near= "
              "is documented as nearest VISIBLE text (W19)",
              "GHOST" not in _n, f"near={_n!r}")

        _n = await _near_of(
            "<div class=f><div style='display:none'><h3>GHOSTLABEL</h3></div>"
            "<div class=body><div class=x><input placeholder='City'></div></div></div>")
        check("NB3d CONTROL: nor does a heading inside a hidden container -- the "
              "sibling is rendered-checked, and so is the heading found inside it",
              "GHOST" not in _n, f"near={_n!r}")
        await nbq.close()

        # ---- HD1-HD1d: THE PAGE'S OWN DESCRIPTION OF A FIELD. The collector already
        # RESOLVED aria-describedby / aria-errormessage (#29 used them to keep help
        # text out of `value=`) and then discarded the text, so a form could state the
        # rule a field enforces, or why the last submit was rejected, and the listing
        # showed a field with no explanation. HD1c/HD1d are the controls: a field that
        # declares nothing pays nothing, and a STALE error node — present in the DOM at
        # all times — is only reported while the field is marked invalid, which is what
        # ARIA says aria-errormessage means.
        hdp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await hdp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await hdp.goto("about:blank")
        await hdp.set_content(
            "<main><form>"
            "<label for=p>Password</label><input id=p type=password aria-describedby=ph>"
            "<div id=ph>Must be at least 8 characters</div>"
            "<label for=c>Card</label>"
            "<input id=c aria-invalid=true aria-errormessage=ce aria-describedby=ch>"
            "<div id=ch>16 digits, no spaces</div><div id=ce>That card number is invalid</div>"
            "<label for=q>Quiet</label><input id=q>"
            "<label for=s>Stale</label><input id=s aria-errormessage=se>"
            "<div id=se>Old error</div>"
            "</form></main>")
        await hdp.wait_for_timeout(150)
        hd = str(await hdp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _row = lambda nm: next((l for l in hd.splitlines() if f'name="{nm}"' in l), "")
        check("HD1 a field's aria-describedby text is surfaced as help=",
              'help="Must be at least 8 characters"' in _row("Password"),
              f"row={_row('Password').strip()[:110]}")
        check("HD1b an INVALID field also reports its declared error message",
              'error="That card number is invalid"' in _row("Card")
              and 'help="16 digits, no spaces"' in _row("Card"),
              f"row={_row('Card').strip()[:130]}")
        check("HD1c CONTROL: a field that declares neither pays nothing",
              bool(_row("Quiet")) and "help=" not in _row("Quiet")
              and "error=" not in _row("Quiet"), f"row={_row('Quiet').strip()[:90]}")
        check("HD1d CONTROL: an error node is not reported unless aria-invalid is true",
              bool(_row("Stale")) and "Old error" not in _row("Stale"),
              f"row={_row('Stale').strip()[:90]}")
        await hdp.close()

        # ---- DR1: A ROW MUST NOT LIST THE SAME REF TWICE. The collapse loop walked a
        # snapshot of `keep` that its own body mutates, so an element already folded
        # away was still processed and deposited its ref onto a third node's list, which
        # the survivor then absorbed. Traced on nytimes (8 rows) and Yahoo Japan (3):
        # `ref_3146 ref_3147 ref_3147 ref_3148`. Nothing was lost, but the row claims
        # more distinct targets than exist.
        drp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await drp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await drp.goto("about:blank")
        await drp.set_content(
            "<main><a href=/x style='display:block'><div style='display:block'>"
            "<span style='display:block'>Inside the War on Hezbollah</span>"
            "</div></a></main>")
        await drp.wait_for_timeout(150)
        dr = str(await drp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _bad = [l for l in dr.splitlines()
                if len(re.findall(r"ref_(\d+)", l)) > 1
                and len(set(re.findall(r"ref_(\d+)", l))) != len(re.findall(r"ref_(\d+)", l))]
        check("DR1 no row repeats a ref", not _bad, f"rows={_bad[:2]}")
        await drp.close()

        # ---- OV1/OV1b: COUNT WHAT THE DROP REMOVES, AND ONLY ADVISE A SCROLL THE PAGE
        # CAN PERFORM. The off-viewport tally re-asked "is this a control" with a TAG
        # LIST while the drop above it used the collector's own rule — #18's asymmetry,
        # third instance. Measured on Syncfusion: 544 dropped, 449 of them
        # td[role=gridcell]/th[role=columnheader] off the right edge, and the page's
        # only spatial note read "4 ... outside the viewport HORIZONTALLY".
        ovp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await ovp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await ovp.goto("about:blank")
        await ovp.set_content(
            "<main><button>Anchor</button>"
            "<table style='position:absolute;left:2200px;top:20px'><tr>"
            "<td role=gridcell tabindex=0>Trustworthiness</td>"
            "<td role=gridcell tabindex=0>Perfect</td></tr></table></main>")
        await ovp.wait_for_timeout(150)
        ov = str(await ovp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("OV1 off-viewport gridcells are counted, not filtered out by a tag list",
              "outside the viewport HORIZONTALLY" in ov
              and "2 interactive element(s) are outside" in ov,
              f"note={next((l for l in ov.splitlines() if 'HORIZONTALLY' in l), 'NONE')[:120]}")
        check("OV1b ...and the page does scroll sideways here, so that is the advice",
              "scroll sideways and re-observe" in ov, "wrong recovery for a scrolling page")

        # The same cells clipped inside a region that scrolls on its own: the WINDOW has
        # nowhere to go, so "scroll sideways" is a false trail of the #23/#33 kind.
        await ovp.set_content(
            "<main><button>Anchor</button>"
            "<div style='width:300px;overflow-x:auto'>"
            "<div style='width:2600px;position:relative;height:40px'>"
            "<table style='position:absolute;left:2200px;top:0'><tr>"
            "<td role=gridcell tabindex=0>Trustworthiness</td>"
            "<td role=gridcell tabindex=0>Perfect</td></tr></table>"
            "</div></div></main>")
        await ovp.wait_for_timeout(150)
        ov2 = str(await ovp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        check("OV1c a page that cannot scroll sideways is not told to",
              "HORIZONTALLY" in ov2 and "scroll sideways and re-observe" not in ov2
              and "does not scroll sideways" in ov2,
              f"note={next((l for l in ov2.splitlines() if 'HORIZONTALLY' in l), 'NONE')[:140]}")
        await ovp.close()

        # ---- CT1/CT1b: THE OVERFLOW LIST IS IN THE ORDER IT CLAIMS, AND EVERY REF IS
        # TYPED. It said "same order as the page" while being sorted by y then x, so a
        # two-column layout came out zipped: on the Java API docs
        # `555:"AbstractTypeVisitor6" 163:"javax.imageio" 557:"AbstractTypeVisitor7"`.
        # And an entry with no resolvable name emitted a BARE integer, so half the list
        # was numbers addressing nothing the reader could identify.
        ctp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await ctp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await ctp.goto("about:blank")
        # Small type so both columns FIT the viewport: the listing is viewport-scoped,
        # so links pushed below the fold are dropped before the cap and there is no
        # overflow list to inspect at all (the first version of this fixture measured
        # nothing for exactly that reason).
        _sty = "display:block;font-size:7px;line-height:8px;margin:0"
        _colA = "".join(f"<a href=/a{i} style='{_sty}'>alpha{i}</a>" for i in range(100))
        _colB = "".join(f"<a href=/b{i} style='{_sty}'>bravo{i}</a>" for i in range(100))
        await ctp.set_content(
            "<main style='display:flex;margin:0'>"
            f"<div style='width:300px'>{_colA}</div>"
            f"<div style='width:300px'>{_colB}</div>"
            "<div><button style='width:30px;height:30px'></button></div></main>")
        await ctp.wait_for_timeout(200)
        ct = str(await ctp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _tail = next((l for l in ct.splitlines() if "OMITTED BUT ACTIONABLE" in l), "")
        _ids = [int(m) for m in re.findall(r"(?:^|\s)(\d+):", _tail)]
        check("CT1 the overflow list is emitted in document order, as it says",
              "document order" in _tail and len(_ids) > 5
              and _ids == sorted(_ids), f"first={_ids[:8]} sorted={_ids == sorted(_ids)}")
        _body = _tail.split("): ", 1)[-1]
        _bare_refs = re.findall(r"(?:^|\s)(\d+)(?=\s|$)", _body)
        check("CT1b every overflow ref carries a label or at least its tag",
              bool(_tail) and not _bare_refs, "bare_refs=" + str(_bare_refs[:5]))

        # ---- CT1c: THE RECOVERY FOR *IDENTICAL* ROWS IS NEITHER OF THE TWO OFFERED.
        # The notice offered `find` and a scoped read. Measured in eval 6 by two
        # agents on one page: 18 download links all named "Скачать локальный файл",
        # separated only by an href the compact listing omits. One of them worked out
        # why BOTH recoveries are wrong there -- find scores 18 identically-labelled
        # rows against each other, and a scoped read returns one article at a time --
        # and said the right tool for "many identical controls, distinguished only by
        # an attribute" is query_elements, "and the notice doesn't mention it".
        _cap = next((l for l in ct.splitlines() if "LARGEST or FIRST" in l), "")
        check("CT1c the cap notice names query_elements for rows that share one "
              "label, since neither find nor a scoped read separates them",
              bool(_cap) and "query_elements(selector" in _cap
              and "share ONE label" in _cap,
              (_cap[:120] or "(no cap notice on this fixture)"))

        # ---- CT1d/CT1e: AND WHEN THEY CARRY NO ATTRIBUTE EITHER ------------
        # CT1c's advice was right about the eval-6 page and incomplete as a rule.
        # Eval 7 met the other half on a grocery catalogue: every card has an
        # identically-named «Добавить» and NONE of them carries href, value or
        # title. What separates them is which CARD the button sits in, and none
        # of the three tools CT1c names expresses containment. The route only
        # exists since 4q, where search_page began reporting the RECORD's ref
        # beside the match -- so this asserts the notice names the tool that
        # PRODUCES that ref, not merely that a card exists.
        check("CT1d the cap notice names containment as the other separator, and "
              "the tool that produces the record's ref",
              bool(_cap) and "WHICH RECORD" in _cap and "search_page" in _cap
              and "read_page(ref_id=" in _cap,
              (_cap[:200] or "(no cap notice on this fixture)"))
        # The eval-7 agent did work out the pairing -- from ref ORDER -- and
        # flagged it as inference rather than fact: "a wrong inference silently
        # adds the wrong product." Refs are document order, which does not make
        # the Nth label belong to the Nth record (#30 settled the same point for
        # fold members: position is not rank).
        check("CT1e the cap notice warns off inferring the pairing from ref order",
              bool(_cap) and "ref ORDER" in _cap,
              (_cap[:200] or "(no cap notice on this fixture)"))

        # ---- CB1/CB1b/CB1c: A CHECKBOX'S value= IS NOT ITS STATE ----------
        # The legend defines `value=` as CURRENT CONTENTS, so `value="true"` on
        # a checkbox reads exactly like "this is ticked". Measured live in
        # eval 7: `input[checkbox] name="Выбрать все" value="true"` while
        # query_elements said checked="false" on all four. An agent that
        # trusted the row would have reported a cart as fully selected when
        # nothing was. #23 fixed the sibling case (value="on", the DOM default)
        # and left this one, because a page that genuinely WRITES the attribute
        # is authored content -- the fix is a key that does not mean state.
        cbp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await cbp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await cbp.goto("about:blank")
        await cbp.set_content(
            "<main>"
            "<label>All <input type=checkbox name=all value='true'></label>"
            "<label>Bare <input type=checkbox name=bare></label>"
            "<label>Typed <input type=text name=t value='hello'></label>"
            "</main>")
        await cbp.wait_for_timeout(150)
        cb = str(await cbp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _all = next((l for l in cb.splitlines() if "name=\"all\"" in l or "All" in l), "")
        check("CB1 an UNCHECKED checkbox does not print its submit value in the "
              "slot that means contents",
              'value="true"' not in cb and 'submits="true"' in cb,
              " // ".join(l.strip()[:70] for l in cb.splitlines() if "checkbox" in l))
        check("CB1b ...and the legend explains the new key and says it is not state",
              "submits=" in cb and "NOT its state" in cb,
              next((l for l in cb.splitlines() if "submits=" in l and "POSTS" in l), "NO LEGEND"))
        # CB1c is the CONTROL and must pass in BOTH arms: a text input's value
        # IS its contents and this change must not touch it. The first version
        # also asserted the submits= count, which is 0 pre-fix -- so it failed
        # ablated and was not a control at all. That half belongs with CB1.
        check("CB1c CONTROL: a text input keeps value= as its contents — this "
              "moved one key for one kind of input, not the slot itself",
              'value="hello"' in cb,
              " // ".join(l.strip()[:70] for l in cb.splitlines() if "[text]" in l))
        check("CB1d a checkbox declaring NO value gains no submits= key, so the "
              "notation appears only where the author chose one",
              cb.count("submits=") == 2,   # one row + one legend line
              f"submits= occurrences={cb.count('submits=')}")
        await cbp.close()

        # ---- NRQ1/NRQ1b/NRQ1c: A DECLARED DISCRIMINATOR BEATS A GUESS -----
        # Measured live in eval 7 on a payment-method group:
        #   ref_2380 [input] [radio] value="yoomoney" near="Банковская карта"
        # A yoomoney radio advertised as the CARD option, and the radio that
        # genuinely IS that option was not returned by find at all -- `near=`
        # counts as content coverage (#27) and this one matched the query.
        # Acting on that ref selects the wrong payment method.
        # `near=` is the nearest VISIBLE text, which in a radio group is
        # routinely a neighbouring option's label; `submits=` is what the member
        # posts, written by the author and different per member by construction.
        nrp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await nrp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await nrp.goto("about:blank")
        await nrp.set_content(
            # NO `name` attribute: that becomes the row's (post-key) identity,
            # and `near=` is only computed for identity-LESS fields -- so a
            # fixture with one never reaches the branch. The live row had
            # exactly this shape: `[radio] value="yoomoney" near="..."`, no name.
            "<main><fieldset>"
            "<input type=radio value='card'><span>Bank card</span>"
            "<input type=radio value='yoomoney'><span>YooMoney</span>"
            "</fieldset>"
            # A member declaring NO value keeps whatever hint it can get.
            "<fieldset><input type=radio><span>Courier</span></fieldset>"
            "</main>")
        await nrp.wait_for_timeout(150)
        nr = str(await nrp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _radios = [l for l in nr.splitlines() if "[radio]" in l]
        check("NRQ1 a radio that declares a submit value drops the adjacency "
              "guess, which in a group names a NEIGHBOUR's option",
              all("near=" not in l for l in _radios if "submits=" in l),
              " // ".join(l.strip()[:72] for l in _radios))
        check("NRQ1b ...and it keeps the declared value, which is the honest "
              "per-member identity",
              'submits="card"' in nr and 'submits="yoomoney"' in nr,
              " // ".join(l.strip()[:72] for l in _radios))
        # CONTROL: a member declaring nothing keeps the hint, because there it is
        # the only thing the listing can say (#37's own reasoning).
        check("NRQ1c CONTROL: a radio declaring NO value still gets its near= "
              "hint — the drop is about a better signal existing, not about radios",
              any("near=" in l and "submits=" not in l for l in _radios),
              " // ".join(l.strip()[:72] for l in _radios))
        await nrp.close()

        # ---- GRP1..GRP9: WHICH RADIO GROUP, so two rows that read alike are
        # not two refs that do OPPOSITE things ------------------------------
        # Two <fieldset>s offering the same options produced BYTE-IDENTICAL rows:
        #   ref_7  | input[radio] name="Basic" submits="basic"
        #   ref_13 | input[radio] name="Basic" submits="basic"
        # "Select Basic in the Support group" is unanswerable from that listing,
        # and clicking the wrong one deselects a sibling the right one does not
        # touch. This is the discrimination failure no presence, name-correctness
        # or reachability ruler can see -- both rows exist, both are named
        # correctly, both are reachable, and the listing still does not determine
        # the action.
        #
        # HTML defines the radio button group exactly (same tree, same form owner,
        # same `name`, type=radio), so this is a declaration repeated, not a
        # heuristic. Measured on the frozen corpus over the 120 radios the
        # collector STAMPED (not kept -- `_walkInject` marks more than become
        # entries): the name attribute reaches 119, a legend-named <fieldset>
        # reaches 0, a named role=radiogroup/group reaches 20.
        grp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await grp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await grp.goto("about:blank")
        await grp.set_content(
            "<main>"
            "<fieldset><legend>Plan</legend>"
            "<label>Basic <input type=radio name=plan value=basic></label>"
            "<label>Pro <input type=radio name=plan value=pro checked></label>"
            "</fieldset>"
            "<fieldset><legend>Support</legend>"
            "<label>Basic <input type=radio name=support value=basic></label>"
            "<label>Pro <input type=radio name=support value=pro></label>"
            "</fieldset>"
            # A radio whose group has no other member: nothing to be confused
            # with, so nothing to say.
            "<section><label>Alone <input type=radio name=solo value=x></label></section>"
            # Two checkboxes sharing a name, and a named text input: neither is a
            # radio group, and HTML declares no group for either.
            "<section><label>Red <input type=checkbox name=colors value=r></label>"
            "<label>Blue <input type=checkbox name=colors value=b></label>"
            "<label>Query <input type=text name=q></label></section>"
            "</main>")
        await grp.wait_for_timeout(180)

        async def _listing(page, fmt):
            return str(await page.evaluate(
                "(function(){ " + COLLECT + "; return _collectInteractivePage("
                "false, null, 'compact', false, false, %r); })()" % fmt))

        g_tree = await _listing(grp, "tree")
        g_flat = await _listing(grp, "flat")

        def _rows(text, needle=""):
            return [l.strip() for l in text.splitlines()
                    if l.lstrip().startswith("ref_") and needle in l]

        def _ident(line):
            """The row as a reader sees it, ref removed -- the same question
            audit_discrimination asks of every printed row."""
            return re.sub(r"^(?:ref_[\w:]+ )+\| ", "", line.strip())

        # GRP1 is the defect itself, asserted in BOTH formats because the
        # collision is in both and a fix that reached only the default would
        # leave `format="flat"` broken (the trap #27 records for `section=`).
        _basic_t = [_ident(l) for l in _rows(g_tree, '"Basic"')]
        _basic_f = [_ident(l) for l in _rows(g_flat, '"Basic"')]
        check("GRP1 two radios of DIFFERENT groups that read alike stop being "
              "byte-identical rows, in both formats",
              len(_basic_t) == 2 and _basic_t[0] != _basic_t[1]
              and len(_basic_f) == 2 and _basic_f[0] != _basic_f[1],
              " // ".join(_basic_t) or "(no Basic rows)")
        check("GRP2 ...and what separates them is the group the PAGE declared, "
              "not anything we invented",
              'group="plan"' in g_tree and 'group="support"' in g_tree
              and 'group="plan"' in g_flat and 'group="support"' in g_flat,
              " // ".join(_rows(g_tree, "[radio]")) or "(no radio rows)")
        # CONTROL. Presence is asserted FIRST: a check that looks up a missing
        # element passes vacuously, and "Alone" has to be on the page for its
        # lack of a key to mean anything.
        _alone = _rows(g_tree, '"Alone"')
        check("GRP3 CONTROL: a radio whose group has ONE member gains no key — a "
              "discriminator that discriminates nothing is dropped",
              len(_alone) == 1 and "group=" not in _alone[0],
              _alone[0] if _alone else "(the lone radio is not listed at all)")
        # CONTROL. HTML defines no checkbox group, and the functional difference
        # is the argument: a radio's membership decides what a click DOES.
        _boxes = _rows(g_tree, "[checkbox]")
        _text = _rows(g_tree, "[text]")
        check("GRP4 CONTROL: two same-named CHECKBOXES and a named text input "
              "gain no key — this reads HTML's radio group, not any name attribute",
              len(_boxes) == 2 and len(_text) == 1
              and all("group=" not in l for l in _boxes + _text),
              " // ".join(_boxes + _text) or "(no checkbox/text rows)")
        check("GRP8 a notation that appears has a legend line that explains it",
              g_tree.count("  - group=") == 1 and "mutually exclusive" in g_tree
              and g_flat.count("  - group=") == 1,
              next((l.strip()[:90] for l in g_tree.splitlines()
                    if l.startswith("  - group=")), "NO LEGEND LINE"))
        await grp.close()

        # GRP5/GRP5b: FOLDING MUST NOT DELETE STATE. A fold is exactly where a
        # radio group lands -- identical siblings are what folds -- and #40 and
        # #41 each shipped a notation that printed on a loose row and vanished
        # inside one. Six identical siblings is the tree's fold threshold.
        gfp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await gfp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await gfp.goto("about:blank")
        await gfp.set_content(
            "<main><form><div>" + "".join(
                "<label>%s <input type=radio name=%s value=%s></label>" % (lab, g, lab.lower())
                for g in ("primary", "accent") for lab in ("Red", "Green", "Blue"))
            + "</div></form></main>")
        await gfp.wait_for_timeout(180)
        gf_tree = await _listing(gfp, "tree")
        gf_flat = await _listing(gfp, "flat")
        _fold_t = next((l for l in gf_tree.splitlines() if "6×" in l), "")
        _fold_f = next((l for l in gf_flat.splitlines() if "6×" in l), "")
        check("GRP5 the group key survives a FOLD, in both formats",
              bool(_fold_t) and bool(_fold_f)
              and _fold_t.count('group="primary"') == 3 and _fold_t.count('group="accent"') == 3
              and _fold_f.count('group="primary"') == 3 and _fold_f.count('group="accent"') == 3,
              (_fold_t.strip()[:190] or "(nothing folded — the fixture must give the "
                                        "tree 6 identical siblings)"))
        # The same assertion stated as what a READER gets: without the key the
        # fold is three indistinguishable pairs sharing one line.
        _mem = re.findall(r'(?<![0-9])\d+:("(?:[^"\\]|\\.)*")((?: group="(?:[^"\\]|\\.)*")?)',
                          _fold_t)
        check("GRP5b ...so a fold of two groups is six distinguishable members, "
              "not three indistinguishable pairs",
              len(_mem) == 6 and len({m[0] + m[1] for m in _mem}) == 6,
              " ".join(m[0] + m[1] for m in _mem) or "(no fold members parsed)")
        await gfp.close()

        # GRP6: "same tree" is the spec's own word for the group's scope, so
        # `getRootNode()` makes the rule correct inside a shadow root for free --
        # which matters because the collector pierces open and closed roots. The
        # light-DOM group beside it is what puts more than one group in the
        # listing, which the gate below requires, and it doubles as proof that the
        # two trees stay separate rather than merging on the shared attribute.
        gsp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await gsp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await gsp.goto("about:blank")
        await gsp.set_content(
            "<main><label>L1 <input type=radio name=light value=a></label>"
            "<label>L2 <input type=radio name=light value=b></label>"
            "<div id=h></div></main><script>"
            "const r=document.getElementById('h').attachShadow({mode:'open'});"
            "r.innerHTML='<label>S1 <input type=radio name=mode value=a></label>"
            "<label>S2 <input type=radio name=mode value=b></label>';</script>")
        await gsp.wait_for_timeout(200)
        gs = await _listing(gsp, "tree")
        check("GRP6 a group living inside a SHADOW ROOT is resolved — the spec's "
              "scope is the tree, which getRootNode() answers",
              gs.count('group="mode"') == 2 and gs.count('group="light"') == 2,
              " // ".join(_rows(gs, "[radio]")) or "(no radio rows in the shadow root)")
        await gsp.close()

        # GRP9 CONTROL, and it is what keeps the key from being a tax on every
        # form: a page declaring exactly ONE radio group prints no key, because
        # there is nothing its members could be confused with. #37's rule for
        # `near=` -- a field every row shares distinguishes none of them.
        # The corpus is what forced this: of the characters the key added across
        # 105 frozen sites, 56% landed on two pages with a single group, one of
        # them repeating `group="nps-score_sq_6"` on eleven radios already
        # labelled "0".."10". Without this check, "print it on every radio" would
        # satisfy GRP1/GRP2/GRP5/GRP6 and tax every form on the web.
        g1p = await browser.new_page(viewport={"width": 1280, "height": 900})
        await g1p.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await g1p.goto("about:blank")
        await g1p.set_content(
            "<main><form>" + "".join(
                "<label>%d <input type=radio name=nps value=%d></label>" % (i, i)
                for i in range(4)) + "</form></main>")
        await g1p.wait_for_timeout(150)
        g1 = await _listing(g1p, "tree")
        check("GRP9 CONTROL: a page declaring ONE radio group prints no key and "
              "no legend line — a discriminator every row shares discriminates none",
              "group=" not in g1 and g1.count("[radio]") >= 4,
              " // ".join(_rows(g1, "[radio]"))
              or next((l.strip()[:120] for l in g1.splitlines() if "×" in l), "(nothing listed)"))
        await g1p.close()

        # GRP7 CONTROL, and it must pass in BOTH arms: a page with no
        # multi-member radio group pays NOTHING -- no row token and no legend
        # line. Without it "print the key on every input" would satisfy every
        # check above while taxing every form on the web.
        gnp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await gnp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await gnp.goto("about:blank")
        await gnp.set_content(
            "<main><button>Go</button><input type=text name=q>"
            "<label>Terms <input type=checkbox name=tos value=1></label></main>")
        await gnp.wait_for_timeout(150)
        gn = await _listing(gnp, "tree")
        check("GRP7 CONTROL: a page with no multi-member radio group emits "
              "neither the key nor its legend line",
              "group=" not in gn and len(_rows(gn)) >= 3,
              " // ".join(_rows(gn)) or "(the fixture listed nothing — vacuous)")
        await gnp.close()

        # GRP10: HTML makes `type` ASCII case-INSENSITIVE and the structured entry
        # stores the RAW attribute (`type: el.getAttribute('type')`), so a
        # case-sensitive "is this a radio" test in the gate above skips
        # `<INPUT TYPE=RADIO>` -- and then, seeing only one group, blanks the key
        # on the group it DID see. Caught before shipping by reading what the
        # field holds rather than one lowercase fixture; this is the guard.
        # (`input[type=radio]` in a selector already matches either case, which is
        # HTML's own case-insensitive-attribute rule and is measured here too.)
        gup = await browser.new_page(viewport={"width": 1280, "height": 900})
        await gup.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await gup.goto("about:blank")
        await gup.set_content(
            "<main><form>"
            "<label>Up A <INPUT TYPE=RADIO NAME=upper VALUE=a></label>"
            "<label>Up B <INPUT TYPE=RADIO NAME=upper VALUE=b></label>"
            "<label>Lo A <input type=radio name=lower value=a></label>"
            "<label>Lo B <input type=radio name=lower value=b></label>"
            "</form></main>")
        await gup.wait_for_timeout(150)
        gu = await _listing(gup, "tree")
        check("GRP10 an UPPERCASE-typed radio group counts as a group, so a page "
              "mixing the two spellings keeps both keys",
              gu.count('group="upper"') == 2 and gu.count('group="lower"') == 2,
              " // ".join(l.strip() for l in gu.splitlines()
                          if l.lstrip().startswith("ref_")) or "(no rows)")
        await gup.close()

        # GRP11/GRP11b: THE THIRD MEMBER RENDERER. #7's >=10-cell ARIA block
        # compacts a grid/listbox/radiogroup into one `mmid:label` line, and it is
        # the one fold #27/#31 did not unify onto `_memberTok` -- so a notation
        # can survive both other folds and vanish here, which is #40/#41's defect.
        # The block header names the ARIA group, which is NOT the HTML radio
        # group: one `role=radiogroup` holding `name=aaa` and `name=bbb` inputs
        # compacts into ONE block of twelve refs belonging to two mutually
        # exclusive sets. Found by probing the renderer, not by reading it.
        gcp = await browser.new_page(viewport={"width": 1280, "height": 1600})
        await gcp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await gcp.goto("about:blank")
        await gcp.set_content(
            "<main><div role=radiogroup aria-label='Mixed'>"
            + "".join("<label>A%d <input type=radio role=radio name=aaa value=%d></label>" % (i, i)
                      for i in range(6))
            + "".join("<label>B%d <input type=radio role=radio name=bbb value=%d></label>" % (i, i)
                      for i in range(6))
            + "</div>"
            # CONTROL population: a listbox of options is compacted by the SAME
            # renderer and must gain nothing -- the key is about radio groups, and
            # an option is not in one.
            + "<div role=listbox aria-label='Cities'>"
            + "".join("<div role=option>City%d</div>" % i for i in range(12))
            + "</div></main>")
        await gcp.wait_for_timeout(220)
        gc_flat = await _listing(gcp, "flat")
        _blk = next((l for l in gc_flat.splitlines() if "radiogroup" in l and "cells" in l), "")
        check("GRP11 the key reaches the >=10-cell ARIA compact block too, so a "
              "block whose header names ONE ARIA group still tells its two HTML "
              "groups apart",
              _blk.count('group="aaa"') == 6 and _blk.count('group="bbb"') == 6,
              _blk.strip()[:200] or "(no compact block — the fixture must exceed the cell threshold)")
        _lb = next((l for l in gc_flat.splitlines() if "listbox" in l and "cells" in l), "")
        check("GRP11b CONTROL: a listbox compacted by that same renderer gains "
              "nothing — grid cells, options and menuitems pay zero",
              bool(_lb) and "group=" not in _lb,
              _lb.strip()[:160] or "(no listbox block — the control is vacuous)")
        await gcp.close()

        # ---- RC1/RC1b: THE RECORD THE CONTEXT CAME FROM, NAMED -------------
        # search_page reports the ATTRIBUTION unit (the element whose own text
        # first contains the match, #32) and quotes context from the nearest
        # enclosing RECORD (#47's climb). Eval 7's last run spent its only
        # overhead call turning a match on a product title into the card's
        # add-to-cart button, because nothing named the card -- a scoped read of
        # the title div holds no button. The climb already stands on the record
        # when it builds the string, so this is a fact in hand.
        rcp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await rcp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await rcp.goto("about:blank")
        await rcp.set_content(
            "<main><article><div>Оливки без косточки</div><div>229 руб</div>"
            "<button>Dobavit</button></article>"
            "<p>Lorem ipsum dolor sit amet consectetur NEEDLE adipiscing elit "
            "sed do eiusmod tempor incididunt ut labore.</p></main>")
        await rcp.wait_for_timeout(150)
        _ = await rcp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()")
        # `_searchTextPage(pattern, OPTS)` -- an options OBJECT, not positionals.
        # My first version passed `false, false, 200, '', 20`, so opts was
        # `false`, every option was ignored and contextChars silently took its
        # 150 default. The suite's own `search()` helper gets this right; these
        # two calls were hand-written and did not.
        rc = await rcp.evaluate(
            "(function(){ " + SEARCH + "; return _searchTextPage("
            "'Оливки', {contextChars: 200}); })()")
        _h = (rc or {}).get("hits") or []
        check("RC1 a match whose context was climbed names the RECORD it came "
              "from, so the card's other controls are reachable in one call",
              bool(_h) and _h[0].get("recordRef")
              and _h[0].get("recordTag") == "article",
              f"{_h[0] if _h else 'NO HIT'}")
        # THE CONTROL NEEDS A MATCH THAT NEVER CLIMBS, which is not the same as
        # one that fills its element -- a match filling its element has NOTHING
        # either side, so `_wants` asks for more and the one-hop fallback (#43)
        # fires. Two wrong versions of this check before the rule was clear:
        # 200 chars around a 52-char paragraph, then 10 chars around the same.
        # What actually stops the climb is real text on BOTH sides within the
        # element's own string.
        rc2 = await rcp.evaluate(
            "(function(){ " + SEARCH + "; return _searchTextPage("
            "'NEEDLE', {contextChars: 10}); })()")
        _h2 = (rc2 or {}).get("hits") or []
        check("RC1b CONTROL: a match whose own element already supplies the "
              "context names NO record — the notation appears only where the "
              "climb actually happened",
              bool(_h2) and not _h2[0].get("recordRef"), f"{_h2[0] if _h2 else 'NO HIT'}")
        await rcp.close()

        # ---- QS1/QS1b/QS1c: A STEPPER'S +/- MUST NOT BOTH TAKE THE QUANTITY
        # The worst-shaped defect eval 7 found. synthLabel's card-pattern branch
        # adopts a PARENT's text for a label-less control -- written for a card
        # whose caption sits outside its one anchor. A quantity stepper is three
        # controls in one small parent, so BOTH buttons came back `button "1"`:
        # the quantity as the accessible name of minus AND plus. Clicking the
        # wrong one at quantity 1 removes the item, so it cannot be guessed.
        # The agent spent a call on an attribute query that could not settle it
        # either and resolved it only with a screenshot.
        # NO PRESENCE-BASED RULER CAN SEE THIS: both buttons are present,
        # listed, named and clickable, so measure_findability scores them a hit.
        qsp = await browser.new_page(viewport={"width": 1280, "height": 900})
        await qsp.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await qsp.goto("about:blank")
        # GEOMETRY MATTERS AND MY FIRST VERSION MISSED THE BRANCH ENTIRELY.
        # The card pattern only fires when the control covers >=30% of the
        # parent's area; 28px buttons in a 120px row is 23%, so the fixture
        # passed in BOTH arms and proved nothing -- the vacuous-fixture problem
        # this project has now found eight times. A real price pill is tight
        # around its stepper, so the buttons DO dominate.
        await qsp.set_content(
            "<main><div style='display:flex;width:64px;height:24px'>"
            "<button style='width:24px;height:24px'><svg width=8 height=8></svg></button>"
            "<span style='width:16px'>1</span>"
            "<button style='width:24px;height:24px'><svg width=8 height=8></svg></button>"
            "</div>"
            # THE CONTROL CASE this branch exists for, on the same page: ONE
            # label-less link dominating a card whose caption sits outside it.
            "<div style='width:200px'>"
            "<a href=/x style='display:block;width:200px;height:120px'>"
            "<svg width=10 height=10></svg></a>"
            "<span>Hero caption</span></div></main>")
        await qsp.wait_for_timeout(200)
        qs = str(await qsp.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
        _btn = [l for l in qs.splitlines() if "button" in l and "svg" not in l.split("|")[0]]
        check("QS1 a stepper's two buttons do NOT both take the quantity between "
              "them as their accessible name",
              '"1"' not in qs or qs.count('"1"') < 2,
              " // ".join(l.strip()[:60] for l in _btn[:3]) or qs[:150])
        check("QS1b CONTROL: the card pattern still works where it was written "
              "for — ONE label-less link, caption outside it",
              '"Hero caption"' in qs,
              " // ".join(l.strip()[:70] for l in qs.splitlines() if "a " in l)[:160])
        await qsp.close()

        # ---- CT2/CT2b: A CLOSED OFF-CANVAS DRAWER MUST NOT OUTRANK THE PAGE.
        # The cap's priority set exists for "what is in front of the user", and
        # `section=dialog` was in it unconditionally. Measured live in eval 6 by
        # two agents independently on one grocery page: two drawers parked at
        # x === innerWidth (`checkout-drawer`, `sberpay-drawer`) resolved to
        # section=dialog and took EVERY one of the 150 slots, pushing the
        # category page the agent had just opened -- its chips and all five
        # product cards -- into OMITTED BUT ACTIONABLE. The collector had
        # already decided `dialogOpen === false` and had already flagged every
        # one of those rows `(off to the side)`.
        # CT2b is the half that matters more: with the dialog genuinely OPEN the
        # priority must still hold, including for its below-fold rows, or this
        # would just be "never prioritise dialogs".
        async def _capshape(open_modal):
            pg = await browser.new_page(viewport={"width": 1280, "height": 900})
            await pg.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
            await pg.goto("about:blank")
            _sty = "display:block;font-size:7px;line-height:8px;margin:0"
            _page = "".join(f"<a href=/p{i} style='{_sty}'>PAGELINK{i}</a>"
                            for i in range(60))
            _drw = "".join(f"<a href=/d{i} style='{_sty}'>DRAWERLINK{i}</a>"
                           for i in range(200))
            # Closed: parked one viewport to the right, rendered, not display:none
            # -- which is why it passes the visibility test legitimately. Open:
            # covering the page, so dialogOpen's own signals fire.
            box = ("position:fixed;left:0;top:0;width:1280px;height:900px;"
                   "background:#fff;z-index:9" if open_modal else
                   "position:fixed;left:1280px;top:0;width:900px;height:900px")
            await pg.set_content(
                f"<main style='margin:0'>{_page}</main>"
                f"<div role=dialog aria-modal='{str(bool(open_modal)).lower()}' "
                f"style='{box};overflow:auto'>{_drw}</div>")
            await pg.wait_for_timeout(200)
            txt = str(await pg.evaluate(
                "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
            await pg.close()
            return txt

        _closed = await _capshape(False)
        _body = _closed.split("OMITTED BUT ACTIONABLE")[0]
        # The invariant is that EVERY on-screen page row survives the cap, not a
        # guess at how many drawer rows remain: once the drawer stops getting
        # guaranteed slots it still competes in reading order, and filling the
        # leftover budget with it is correct. The first version of this check
        # asserted `drawer < 60` -- an outcome I predicted rather than the
        # property -- and it failed on working code.
        check("CT2 a CLOSED off-canvas drawer does not take the cap's slots from "
              "the page the user is actually on",
              all(f"PAGELINK{i}\"" in _body for i in range(60)),
              f"page_rows_shown={sum(1 for i in range(60) if f'PAGELINK{i}' in _body)}/60 "
              f"drawer_rows={_body.count('DRAWERLINK')}")
        _open = await _capshape(True)
        _obody = _open.split("OMITTED BUT ACTIONABLE")[0]
        check("CT2b CONTROL: when the dialog really IS open its rows keep their "
              "priority, below-fold ones included",
              "MODAL/DIALOG IS CURRENTLY OPEN" in _open
              and _obody.count("DRAWERLINK") > 100,
              f"banner={'yes' if 'MODAL' in _open else 'NO'} "
              f"drawer_rows={_obody.count('DRAWERLINK')}")
        await ctp.close()

        # ---- TK: the matcher that ACTS must fold the way the one that RANKS does
        # mcp_server.py's find() folds NFD and drops the combining marks the fold
        # leaves behind; the option matchers normalised with NFC and then
        # lowercased. NFC cannot undo the fold: Unicode lowercases U+0130 (İ) to
        # "i" + U+0307 COMBINING DOT ABOVE and there is no precomposed character to
        # recompose that into, so the result never equalled ASCII "i". One concept,
        # two spellings — the tool that ranks was right and the tool that ACTS was
        # not. Driven through the REAL _selectNativePage / _radioMatchPage, because
        # the four `norm` copies are separately injected (P2 pins them identical).
        tk = await browser.new_page(viewport={"width": 900, "height": 700})
        await tk.goto("about:blank")
        await tk.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<select id='tk-city'><option>Ankara</option><option>İstanbul</option>"
            "<option>İzmir</option><option>Bursa</option></select>"
            # Dakuten: NFD decomposes バ to ハ + U+3099 and パ to ハ + U+309A. These
            # marks are Mn like any accent and are PHONEMIC, so a fold that drops
            # them folds three different words together.
            "<select id='tk-jp'><option>ハス</option><option>バス</option>"
            "<option>パス</option><option>ビール</option><option>ピール</option>"
            "<option>ヒール</option></select>"
            # Mc SPACING combining marks. A Devanagari matra is Mc with combining
            # class 0, so `\\p{M}` would delete it and का would become क — the kana
            # bug reinvented in Hindi. `\\p{Mn}` is what keeps these two apart.
            "<select id='tk-in'><option>क</option><option>का</option>"
            "<option>किताब</option></select>"
            "<select id='tk-eu'><option>Ελλάδα</option><option>Tiếng Việt</option>"
            "<option>Café</option><option>Mexico</option></select>"
            "<label for='tk-r1'>İzmir</label><input id='tk-r1' type='radio' name='tkg'>"
            "<label for='tk-r2'>Ankara</label><input id='tk-r2' type='radio' name='tkg'>"
            "</body>", wait_until="domcontentloaded")
        await tk.wait_for_timeout(80)

        async def _sel(sel, text):
            await tk.evaluate(f"() => {{ document.querySelector('{sel}').selectedIndex = 0; }}")
            return await tk.evaluate(
                "([s, t]) => { " + SELECTNATIVE + "; return _selectNativePage(s, t); }",
                [sel, text])

        _r = await _sel("#tk-city", "Istanbul")
        check("TK1 an ASCII-spelled request selects the Turkish İ option",
              bool(_r.get("ok")) and _r.get("actual") == "İstanbul",
              f"ok={_r.get('ok')} actual={_r.get('actual')!r} — NFC cannot recompose "
              "i+U+0307, so this was REFUSED")
        _r = await _sel("#tk-city", "istanbul")
        check("TK1b ...and so does the all-lowercase spelling",
              bool(_r.get("ok")) and _r.get("actual") == "İstanbul",
              f"ok={_r.get('ok')} actual={_r.get('actual')!r}")
        _r = await _sel("#tk-city", "izmir")
        check("TK1c ...and a second Turkish İ word, so TK1 is not one lucky string",
              bool(_r.get("ok")) and _r.get("actual") == "İzmir",
              f"ok={_r.get('ok')} actual={_r.get('actual')!r}")
        _r = await _sel("#tk-city", "Ankara")
        check("TK2 CONTROL: a plain ASCII option still resolves exactly",
              bool(_r.get("ok")) and _r.get("actual") == "Ankara",
              f"ok={_r.get('ok')} actual={_r.get('actual')!r}")
        # Without this, "match everything" would pass TK1-TK1c.
        _r = await _sel("#tk-city", "Trabzon")
        check("TK2b CONTROL: a text that is NOT an option is still refused",
              not _r.get("ok"), f"ok={_r.get('ok')} msg={_r.get('msg')!r}")
        _r = await _sel("#tk-eu", "Cafe")
        check("TK1d an unaccented request reaches the accented option, like find() does",
              bool(_r.get("ok")) and _r.get("actual") == "Café",
              f"ok={_r.get('ok')} actual={_r.get('actual')!r}")
        # TK3: THE KANA COLLISION SET. Note what this does and does NOT pin — the
        # pre-fix code was RIGHT about kana (NFC kept the three apart), so this
        # cannot fail against it. Its failing arm is a fold that drops U+3099/U+309A
        # with the rest of the Mn marks: ハス / バス / パス all become ハス and a
        # request for one lands on another, under ok:true. That is the bug the
        # Turkish fix would have imported, and these six are the only thing between.
        for _want in ("ハス", "バス", "パス", "ビール", "ピール", "ヒール"):
            _r = await _sel("#tk-jp", _want)
            check(f"TK3 CONTROL: {_want} selects {_want} — voicing is phonemic, not an accent",
                  bool(_r.get("ok")) and _r.get("actual") == _want,
                  f"ok={_r.get('ok')} actual={_r.get('actual')!r}")
        # The Mc half of the same rule: `\p{M}` instead of `\p{Mn}` merges these.
        for _want in ("क", "का", "किताब"):
            _r = await _sel("#tk-in", _want)
            check(f"TK5 CONTROL: {_want} selects {_want} — a matra is Mc, not an accent",
                  bool(_r.get("ok")) and _r.get("actual") == _want,
                  f"ok={_r.get('ok')} actual={_r.get('actual')!r}")
        # Exact-spelling round trips in scripts the fold touches. These pass in
        # BOTH arms, which is what makes them controls: the fold must not have
        # broken the case that already worked.
        for _want in ("Ελλάδα", "Tiếng Việt"):
            _r = await _sel("#tk-eu", _want)
            check(f"TK6 CONTROL: the exact spelling {_want} still round-trips",
                  bool(_r.get("ok")) and _r.get("actual") == _want,
                  f"ok={_r.get('ok')} actual={_r.get('actual')!r}")
        # A SECOND injected copy of the same `norm`. These functions lose their
        # closure, so the duplication is forced and each copy is its own untested
        # link (#19/rule 13) — fixing one and not the others is how they drifted.
        _rm = await tk.evaluate(
            "([s, t]) => { " + RADIOMATCH + "; return _radioMatchPage(s, t); }",
            ["#tk-r1", "izmir"])
        check("TK4 _radioMatchPage folds the same way (a separate injected copy)",
              bool(_rm) and _rm.get("label") == "izmir" and not _rm.get("err"),
              f"{_rm!r}")
        await tk.close()

        # ---- RA1-RA6: what `recordAtoms` may contain -------------------------
        # A recorded flow step that resolves by ORDINAL can bind to the wrong row
        # after a sort. `recordAtoms` is the witness that stops it (#83): the text
        # unique to a crowd member's own record. It walked EVERY text node in that
        # record, hidden ones included — so an atom could be a string no user can
        # see, which is a witness to something they cannot check, and it stops
        # matching the moment that subtree's state changes. Same question
        # `_namable` already answers for a NAME (#37).
        #
        # Measured on the frozen corpus before shipping: 22.3% of every recorded
        # witness was invisible text (5,641 of 25,258 atoms, 32.1% of members), it
        # decided uniqueness for 0.2%, and removing it took out 16 silent
        # mis-binds while introducing 4.
        #
        # RA4 and RA7 are deliberately ABSENT. They belonged to the OTHER half of
        # that reconciliation — swapping the record rule from the declared tag list
        # to a structural one — which was MEASURED AND REJECTED: it finds a record
        # for 90.6% of descriptors against 50.2% and is WRONG more often, because a
        # tighter record stops discriminating. Their evidence is in
        # docs/research/RECORD-ATOMS-RECONCILIATION-2026-11.md, not in a standing
        # red check for a design nobody shipped.
        ra = await browser.new_page(viewport={"width": 1280, "height": 900})
        await ra.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        # A NEW DOCUMENT IS REQUIRED HERE — see the note above C13.
        await ra.goto("about:blank")

        _RA_DATA = [("Acme Ltd", "INV-1001"), ("Beta Inc", "INV-1002"),
                    ("Gamma Co", "INV-1003")]

        def _ra_row(tag, co, inv, k, hidden):
            hid = f'<div style="display:none">HIDDENTOKEN-{k}</div>' if hidden else ""
            return (f'<{tag} class=row><span>{co}</span><span>{inv}</span>{hid}'
                    f'<div class=acts><span>Actions</span>'
                    f'<button onclick="void 0">Delete</button></div></{tag}>')

        async def _ra_atoms(tag, hidden=True, rows=None):
            data = _RA_DATA if rows is None else rows
            body = "".join(_ra_row(tag, c, i, k + 1, hidden)
                           for k, (c, i) in enumerate(data))
            await ra.goto("about:blank")
            await ra.set_content("<!doctype html><meta charset=utf-8><body><main>"
                                 f"<div class=t>{body}</div></main></body>")
            out = await ra.evaluate(
                "(function(){ " + COLLECT
                + "; return _collectInteractivePage(true, null, 'brief'); })()") or []
            hits = [e for e in out if e.get("clickable")]
            return (hits[0].get("recordAtoms") or []) if hits else []

        _li = await _ra_atoms("li")
        check("RA1 a record's HIDDEN text is not a recorded witness",
              bool(_li) and not any("HIDDENTOKEN" in x for x in _li), f"{_li!r}")
        check("RA2 CONTROL: the record's VISIBLE text still is",
              "INV-1001" in _li, f"{_li!r}")
        _plain = await _ra_atoms("li", hidden=False)
        check("RA3 CONTROL: a row with nothing hidden is byte-identical",
              _plain == [x for x in _li if "HIDDENTOKEN" not in x],
              f"{_plain!r} vs {_li!r}")
        check("RA5 CONTROL: a declared record still yields one",
              bool(_li) and "INV-1001" in _li, f"{_li!r}")
        _lone = await _ra_atoms("li", rows=[("Acme Ltd", "INV-1001")])
        check("RA6 CONTROL: a lone row is still recorded, so RA1 is not "
              "measuring an empty list",
              bool(_lone) and "INV-1001" in _lone, f"{_lone!r}")
        await ra.close()

        # ---- RA7/RA7b: ARIA'S HALF OF THE RECORD LIST ------------------------
        # The record selector had HTML's elements and not their ARIA equivalents,
        # so the SAME grid with the SAME data and the SAME tie behaved
        # differently by markup: a `<tr>` row yielded a witness and a
        # `div[role=row]` row yielded none. That is the enterprise grid shape --
        # every data-grid library builds rows from divs -- and a target with no
        # witness falls to a bare ordinal, which #72 measured at 94.4% WRONG
        # under a re-sort with 0% refusals. The control is the <tr> half, which
        # passes in both arms: without it "give everything a witness" would
        # satisfy the assertion.
        rr = await browser.new_page(viewport={"width": 1000, "height": 800})
        await rr.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await rr.goto("about:blank")
        await rr.set_content(
            "<!doctype html><meta charset=utf-8><body style='margin:0'>"
            "<table><tbody>"
            "<tr><td>INV-1001</td><td>Acme Ltd</td>"
            "<td><button onclick='void 0'>Delete</button></td></tr>"
            "<tr><td>INV-1002</td><td>Initech</td>"
            "<td><button onclick='void 0'>Delete</button></td></tr>"
            "</tbody></table>"
            "<div role=table>"
            "<div role=row><span role=cell>INV-2001</span><span role=cell>Stark</span>"
            "<span role=cell><button onclick='void 0'>Delete</button></span></div>"
            "<div role=row><span role=cell>INV-2002</span><span role=cell>Wayne</span>"
            "<span role=cell><button onclick='void 0'>Delete</button></span></div>"
            "</div></body>")
        await rr.wait_for_timeout(150)
        _rre = await rr.evaluate(
            "(function(){ " + COLLECT
            + "; return _collectInteractivePage(true,null,'compact',false,false,'tree'); })()")
        _dels = [e for e in _rre
                 if (e.get("label") or e.get("name") or "") == "Delete"]
        _aria = [e for e in _dels
                 if any("INV-2" in a for a in (e.get("recordAtoms") or []))]
        _html = [e for e in _dels
                 if any("INV-1" in a for a in (e.get("recordAtoms") or []))]
        check("RA7 a row-action button in a div[role=row] grid gets a record "
              "witness, as the identical <tr> grid already did",
              len(_aria) == 2,
              f"aria rows witnessed={len(_aria)} of 2; "
              f"atoms={[e.get('recordAtoms') for e in _dels]}")
        check("RA7b CONTROL: the <tr> half is unchanged",
              len(_html) == 2, f"tr rows witnessed={len(_html)} of 2")
        await rr.close()

        # ---- CD1-CD9: ACCNAME 2F TAKES EACH CHILD'S *NAME*; `_contentName` TAKES ITS
        # *TEXT*. They are the same string for almost all markup, and come apart when a
        # child's identity is an ATTRIBUTE and it renders no text -- an icon. #34 recorded
        # it as a characterisation; #115 found its degenerate case live, where there is no
        # other text at all so the ROW carries no identity: 54 rows, and of 24 on one site
        # 10 had the name on a row INSIDE the control, 5 only elsewhere, and 9 NOWHERE in
        # the listing. The last nine are #74's defect class with live instances.
        #
        # THE ROW SHAPE IS THE ASSERTION, NOT THE PRESENCE OF THE STRING. `near=` carries
        # neighbouring text, so `"Search" in listing` passes against the BROKEN collector
        # and proves nothing -- #93 found three vacuous fixtures on this exact code path
        # for exactly that reason, two of them its own.
        cdp_ = await browser.new_page(viewport={"width": 1280, "height": 900})
        await cdp_.add_init_script(path=str(ROOT / "extension" / "listener_tag.js"))
        await cdp_.goto("about:blank")
        CD_WC = ("<script>"
                 "customElements.define('zz-icon', class extends HTMLElement {});"
                 "customElements.define('zz-button', class extends HTMLElement {"
                 " connectedCallback(){ if (this.shadowRoot) return;"
                 " this.attachShadow({mode:'open'}).innerHTML ="
                 " '<button part=base type=button><slot></slot></button>'; }});"
                 "</script>"
                 "<style>zz-icon,.ic{display:inline-block;width:18px;height:18px;"
                 "background:#444}</style>")

        async def _cd_row(html, needle):
            await cdp_.set_content(CD_WC + html)
            await cdp_.wait_for_timeout(150)
            lst = str(await cdp_.evaluate(
                "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()"))
            return next((l for l in lst.splitlines() if needle in l), "")

        # The live shape: the row we print is the host's SHADOW button, and the named icon
        # sits in the host's LIGHT dom behind a <slot>. Measured on the shipped collector:
        # innerText '', textContent '', and `querySelector('[aria-label]')` -- synthLabel's
        # rescue -- FALSE, because a querySelector does not cross a slot boundary.
        _cd1 = await _cd_row("<zz-button><zz-icon aria-label='Search'></zz-icon></zz-button>",
                             "button")
        check("CD1 a named icon behind a SLOT boundary names the control",
              'button "Search"' in _cd1, f"row={_cd1.strip()[:90]!r}")
        # CD1b IS A SECOND FIX ASSERTION, NOT A CONTROL, and it is labelled that way
        # because it FAILS on the pre-fix collector -- #114 made the identical mistake
        # with LB3 and had to relabel it. Its job is to close the vacuity CD1 cannot:
        # `"Search" in listing` passes pre-fix, because the word survives in the `near=`
        # hint on a neighbouring row. Pre-fix this row reads `button (unlabeled)`.
        check("CD1b ...and the row's own identity slot holds it, not a near= hint",
              "(unlabeled" not in _cd1, f"row={_cd1.strip()[:90]!r}")

        # synthLabel has an aria-label branch and NO aria-labelledby branch at all, so
        # this one is missed in the light DOM too.
        _cd2 = await _cd_row("<button><span class=ic aria-labelledby=cdlb></span></button>"
                             "<span id=cdlb hidden>Delete row</span>", "button")
        check("CD2 a child's aria-labelledby names the control",
              'button "Delete row"' in _cd2, f"row={_cd2.strip()[:90]!r}")

        # synthLabel's querySelector returns the FIRST match only, so the second named
        # child was silently dropped; AccName concatenates and Chrome answers "Prev Next".
        _cd3 = await _cd_row("<button><span class=ic aria-label='Prev'></span>"
                             "<span class=ic aria-label='Next'></span></button>", "button")
        check("CD3 every named child contributes, not just the first",
              'button "Prev Next"' in _cd3, f"row={_cd3.strip()[:90]!r}")

        # CONTROL. A child that HAS text keeps contributing its text. This is also the
        # shape `audit_name_correctness.py`'s firing proof stands on, so a change here is
        # a change to the instrument as well as to the collector.
        _cd4 = await _cd_row("<a href=#cdx>Deadline <button aria-label='Why this deadline'>"
                             "?</button></a>", "Deadline")
        check("CD4 CONTROL: a child that HAS text still contributes its text",
              '"Deadline ?"' in _cd4, f"row={_cd4.strip()[:90]!r}")

        _cd5 = await _cd_row("<button><span>Submit form</span></button>", "Submit form")
        check("CD5 CONTROL: an ordinary labelled control is unchanged",
              'button "Submit form"' in _cd5, f"row={_cd5.strip()[:90]!r}")

        # A NESTED CONTROL IS NOT ITS CONTAINER'S LABEL. An icon-only dismiss button
        # inside a card link renders no text, so a rule keyed only on "the child
        # contributes no text" absorbs its label and renames the link. synthLabel decided
        # this once already -- "A PARENT HOLDING A SECOND CONTROL IS A GROUP, AND ITS TEXT
        # LABELS THE GROUP, NOT THIS CONTROL" -- measured in eval 7 on a quantity stepper
        # where both buttons came back named after the QUANTITY. This passes on the
        # pre-fix collector AND on the fix, and FAILS on the unguarded variant, which is
        # what stops a later simplification reintroducing it.
        _cd6 = await _cd_row("<a href=#cdy>Read the report <button aria-label='Dismiss this card'>"
                             "<svg width=10 height=10><rect width=10 height=10/></svg>"
                             "</button></a>", "Read the report")
        check("CD6 CONTROL: a nested CONTROL's label is not absorbed by its container",
              '"Read the report"' in _cd6 and "Dismiss" not in _cd6,
              f"row={_cd6.strip()[:90]!r}")

        # CONTROLS that keep this a DECLARATION rule (PRINCIPLES 1): a `_declName` that
        # returned a tag name, a class token or anything it invented would satisfy
        # CD1-CD3 and nothing else here would notice.
        _cd7 = await _cd_row("<button><span class=ic></span></button>", "button")
        check("CD7 CONTROL: a child that declares nothing still names nothing",
              "(unlabeled" in _cd7, f"row={_cd7.strip()[:90]!r}")
        _cd8 = await _cd_row("<zz-button><zz-icon></zz-icon></zz-button>", "button")
        check("CD8 CONTROL: an UNnamed icon behind a slot stays unlabeled",
              "(unlabeled" in _cd8, f"row={_cd8.strip()[:90]!r}")

        # CD9 -- AccName step 2A: a HIDDEN node contributes nothing, and
        # `aria-hidden="true"` is hidden. `_namable` asks the RENDERING question, which an
        # aria-hidden icon passes: it is painted, it is just declared absent from the
        # accessibility tree. This is the live markup that made
        # `BREAKS_A_CORRECT_NAME` read 5 -- Ant Design's `anticon` ships `aria-label` and
        # `aria-hidden` on the SAME element, so it is a library idiom and not one page's
        # mistake. Passes on HEAD (which never reads the attribute) and on the fix;
        # FAILS on a version of the fix without the 2A rule.
        _cd9 = await _cd_row("<label><span>Search Keyword(s)</span>"
                             "<i class=ic aria-label='icon: search' aria-hidden='true'></i>"
                             "<input></label>", "Search Keyword")
        check("CD9 CONTROL: an aria-hidden child donates no name (AccName 2A)",
              '"Search Keyword(s)"' in _cd9 and "icon: search" not in _cd9,
              f"row={_cd9.strip()[:90]!r}")
        await cdp_.close()

        await browser.close()

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} widget-zoo checks passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
