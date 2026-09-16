"""Screenshot planet.html at 1440x900, 1024x768, 375x812 — at load and after
clicking the day/night toggle; record console errors and whether the canvas
pixels changed after the toggle."""
import sys, json
from pathlib import Path
from playwright.sync_api import sync_playwright

html = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
report = {"viewports": {}, "errors": [], "console": []}
with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"])
    for w, h in ((1440, 900), (1024, 768), (375, 812)):
        page = browser.new_page(viewport={"width": w, "height": h}, offline=False)
        page.on("pageerror", lambda e: report["errors"].append(f"{w}x{h}: {e}"))
        page.on("console", lambda m: report["console"].append(f"{w}x{h} {m.type}: {m.text[:160]}") if m.type in ("error", "warning") else None)
        page.goto(html.as_uri(), wait_until="load")
        page.wait_for_timeout(2500)
        page.screenshot(path=str(out / f"load-{w}x{h}.png"))
        # a rough "does it animate" probe: two canvas hashes 600ms apart
        probe = """() => { const c=document.querySelector('canvas'); if(!c) return null;
            const gl=c.getContext('webgl2')||c.getContext('webgl'); const w=c.width,h=c.height;
            let sum=0; try { const px=new Uint8Array(4*64); gl && gl.readPixels(Math.floor(w/2)-4, Math.floor(h/2)-4, 8, 8, gl.RGBA, gl.UNSIGNED_BYTE, px); for (const v of px) sum+=v; } catch(e) { return 'err:'+e; }
            return {w, h, sum, ctx: gl ? (gl instanceof WebGL2RenderingContext ? 'webgl2':'webgl') : 'none'} }"""
        before = page.evaluate(probe)
        # find the toggle: a button/label whose text mentions day or night or toggle
        info = page.evaluate("""() => [...document.querySelectorAll('button, input[type=checkbox], label, [role=switch], a')]
            .filter(e => /day|night|toggle/i.test((e.textContent||'') + ' ' + (e.id||'') + ' ' + (e.getAttribute('aria-label')||'')))
            .map(e => ({tag: e.tagName, id: e.id, text: (e.textContent||'').trim().slice(0,40), visible: !!(e.offsetParent)}))""")
        clicked = None
        for cand in info:
            sel = f"#{cand['id']}" if cand["id"] else None
            try:
                loc = page.locator(sel) if sel else page.get_by_text(cand["text"], exact=False)
                loc.first.click(timeout=3000)
                clicked = cand
                break
            except Exception as e:
                continue
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / f"toggled-{w}x{h}.png"))
        after = page.evaluate(probe)
        body_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        report["viewports"][f"{w}x{h}"] = {"toggle_candidates": info, "clicked": clicked, "before": before, "after": after,
                                           "body_bg_after": body_bg,
                                           "scroll": page.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")}
        page.close()
    browser.close()
(out / "report.json").write_text(json.dumps(report, indent=1))
print(json.dumps(report, indent=1)[:4000])
