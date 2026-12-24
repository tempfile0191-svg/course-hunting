"""
StudyBullet -> Udemy link collector.

For every course on the StudyBullet front page:
  1. open the course page and scroll down
  2. click the red "Enroll for Free" button
  3. if no Udemy redirect happens, wait for the green "Enroll for Free" button and click it
  4. capture the final Udemy URL
  5. send "N. Course name + URL" to a Telegram chat
Results are saved to runs/run_<timestamp>.json.

Configuration (environment variables):
  TG_TOKEN        Telegram bot token (required unless DRY_RUN=1)
  TG_CHAT_ID      Telegram chat id to send messages to (required unless DRY_RUN=1)
  MAX_COURSES     optional, only process the first N courses (for testing)
  DRY_RUN         set to 1 to skip Telegram sending
  START_INDEX     optional, 1-based index to start from (default 1)
"""

import asyncio
import json
import os
import sys
import time
import urllib.parse
import urllib.request

from playwright.async_api import async_playwright

HOME = "https://studybullet.com/"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RUNS_DIR = os.path.join(BASE_DIR, "runs")

TG_TOKEN = os.environ.get("TG_TOKEN", "")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "")
DRY_RUN = os.environ.get("DRY_RUN", "") == "1"
MAX_COURSES = int(os.environ.get("MAX_COURSES", "0") or 0)
START_INDEX = int(os.environ.get("START_INDEX", "1") or 1)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def tg_send(text):
    if DRY_RUN:
        log("[dry-run] would send:", text.replace("\n", " | "))
        return True
    if not TG_TOKEN or not TG_CHAT_ID:
        log("telegram not configured (TG_TOKEN / TG_CHAT_ID missing)")
        return False
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = urllib.parse.urlencode(
        {"chat_id": TG_CHAT_ID, "text": text, "disable_web_page_preview": "true"}
    ).encode()
    for _ in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30) as r:
                return json.loads(r.read().decode()).get("ok", False)
        except Exception as e:
            log("telegram error:", e)
            time.sleep(2)
    return False


async def collect_course_links(page):
    for attempt in (1, 2):
        try:
            await page.goto(HOME, wait_until="domcontentloaded", timeout=90000)
            break
        except Exception as e:
            if attempt == 2:
                raise
            log("homepage load failed, retrying once in 10s:", str(e)[:200])
            await page.wait_for_timeout(10000)
    await page.wait_for_timeout(3000)
    return await page.evaluate(
        """() => {
        const out=[]; const seen=new Set();
        document.querySelectorAll('a[href*="/course/"]').forEach(a=>{
            const h=a.href.split('#')[0];
            if(/\\/course\\/(tag|author|category)\\//.test(h)) return;
            if(/\\/course\\/?$/.test(h)) return;
            if(!seen.has(h)){seen.add(h); out.push(h);}
        });
        return out;
    }"""
    )


async def wait_for_udemy(candidates, timeout_s):
    """Wait until one of this course's pages lands on udemy.com. Returns the URL or None."""
    end = time.time() + timeout_s
    while time.time() < end:
        for pg in candidates():
            if pg.is_closed():
                continue
            if "udemy.com" in (pg.url or ""):
                try:
                    await pg.wait_for_load_state("domcontentloaded", timeout=20000)
                except Exception:
                    pass
                await asyncio.sleep(1.5)
                return pg.url
        await asyncio.sleep(0.5)
    return None


async def scroll_to_bottom(page):
    last = -1
    for _ in range(30):
        h = await page.evaluate("document.body.scrollHeight")
        await page.mouse.wheel(0, 900)
        await page.wait_for_timeout(700)
        y = await page.evaluate("window.scrollY + window.innerHeight")
        if y >= h - 5 and h == last:
            break
        last = h


JS_CLICK_ENROLL = """(wantGreen) => {
    const cands=[];
    document.querySelectorAll('a,button,input[type=button],input[type=submit]').forEach(e=>{
        const t=(e.innerText||e.value||'').trim();
        if(!/enroll\\s*for\\s*free/i.test(t)) return;
        const r=e.getBoundingClientRect();
        if(r.width===0||r.height===0) return;
        const m=(getComputedStyle(e).backgroundColor.match(/\\d+/g)||[0,0,0]).map(Number);
        const [R,G,B]=m;
        cands.push({e, isGreen: G > R+30 && G > B+10, isRed: R > G+100 && R > B+100, text:t, href:e.href||''});
    });
    const pick = cands.find(c => wantGreen ? c.isGreen : c.isRed);
    if(!pick) return {clicked:false};
    pick.e.scrollIntoView({block:'center'});
    pick.e.click();
    return {clicked:true, text:pick.text, href:pick.href};
}"""


async def process_course(context, url):
    page = await context.new_page()
    info = {"studybullet_url": url, "udemy_url": None, "ok": False}
    extra_pages = []  # pages opened by clicks on this course only

    def candidates():
        return [page] + extra_pages

    def track_new_pages():
        for pg in context.pages:
            if pg is not page and pg not in extra_pages:
                extra_pages.append(pg)

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=90000)
        await page.wait_for_timeout(2000)
        h1 = await page.evaluate("() => (document.querySelector('h1')||{}).innerText || ''")
        info["course_name"] = (h1 or (await page.title())).replace(" - StudyBullet.com", "").strip()

        await scroll_to_bottom(page)
        await page.wait_for_timeout(1500)

        # Step 1: red "Enroll for Free" button
        r1 = await page.evaluate(JS_CLICK_ENROLL, False)
        log("  red click:", r1.get("clicked"), r1.get("text", ""))
        info["red_clicked"] = bool(r1.get("clicked"))
        if r1.get("clicked"):
            await page.wait_for_timeout(3000)
            track_new_pages()
        udemy = await wait_for_udemy(candidates, 12)

        if udemy is None:
            # Step 2: no redirect -> the green "Enroll for Free" button appears after a few seconds
            log("  no udemy redirect after red; waiting for green button...")
            info["green_needed"] = True
            green_clicked = False
            for _ in range(25):
                await scroll_to_bottom(page)
                r2 = await page.evaluate(JS_CLICK_ENROLL, True)
                if r2.get("clicked"):
                    green_clicked = True
                    log("  green click:", r2.get("text", ""))
                    break
                await page.wait_for_timeout(1000)
            info["green_clicked"] = green_clicked
            if green_clicked:
                await page.wait_for_timeout(3000)
                track_new_pages()
                udemy = await wait_for_udemy(candidates, 45)

        info["udemy_url"] = udemy
        info["ok"] = udemy is not None
        if udemy is None:
            info["note"] = "udemy redirect not detected"
    except Exception as e:
        info["error"] = str(e)[:300]
    finally:
        for pg in extra_pages + [page]:
            try:
                await pg.close()
            except Exception:
                pass
    return info


async def main():
    os.makedirs(RUNS_DIR, exist_ok=True)
    run_file = os.path.join(RUNS_DIR, f"run_{time.strftime('%Y%m%d_%H%M')}.json")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        )
        lp = await context.new_page()
        links = await collect_course_links(lp)
        await lp.close()
        log("courses found:", len(links))
        if MAX_COURSES:
            links = links[:MAX_COURSES]

        results = []
        for idx in range(START_INDEX, len(links) + 1):
            url = links[idx - 1]
            log(f"[{idx}/{len(links)}] {url}")
            info = await process_course(context, url)
            info["no"] = idx
            results.append(info)
            log("  =>", info.get("course_name"), "|", info.get("udemy_url"), "|", info.get("error", ""))

            with open(run_file, "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=1)

            if info.get("udemy_url"):
                msg = f"{idx}. {info.get('course_name', 'Unknown course')}\n{info['udemy_url']}"
            else:
                msg = f"{idx}. {info.get('course_name', url)}\nURL পাওয়া যায়নি ({info.get('error', info.get('note', ''))})"
            log("  telegram sent:", tg_send(msg))

        await browser.close()
        ok = sum(1 for r in results if r.get("ok"))
        log(f"done. ok={ok}/{len(results)}  saved={run_file}")
        if ok == 0 and results:
            sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
