"""Weekly Ahrefs reader: once a week, at a random time Monday-Wednesday (after Ahrefs' Sunday site check), open each
site's Ahrefs Site Audit overview and Site Explorer overview in Ed's server browser (already signed in to Ahrefs),
copy the visible page text into /out, and close the tab. It reads only; it never clicks, types or submits.

It can reach only the browser (internal network), only opens fixed https://app.ahrefs.com addresses built from
AHREFS_SITES, and the Command Center turns the saved text into numbers and Site fixes ideas.

Run with --now to read once immediately (for testing).
"""
import asyncio, json, os, random, socket, sys, time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

import httpx, websockets

CDP = os.environ.get("BROWSER_CDP", "http://chromium:9223")
OUT = os.environ.get("OUT_DIR", "/out")
TZ = timezone(timedelta(hours=-7))  # Arizona, no daylight saving
SITES = [p.split("=", 1) for p in os.environ.get("AHREFS_SITES", "").split(",") if "=" in p]
STATE = os.path.join(OUT, "next_run.txt")


def log(*a):
    print(datetime.now(TZ).strftime("%Y-%m-%d %H:%M"), *a, flush=True)


def next_window(now: datetime) -> datetime:
    """A random moment between 8 AM and 10 PM on a random day of the next Monday-Wednesday stretch, 10+ minutes away."""
    soon = now + timedelta(minutes=10)
    end = lambda d: datetime(d.year, d.month, d.day, 22, tzinfo=TZ)
    d = now.date()
    while not (d.weekday() <= 2 and end(d) > soon):
        d += timedelta(days=1)
    days = [d + timedelta(days=k) for k in range(0, 3 - d.weekday())]
    day = random.choice(days)
    lo = max(datetime(day.year, day.month, day.day, 8, tzinfo=TZ), soon)
    return lo + timedelta(seconds=random.uniform(0, (end(day) - lo).total_seconds()))


async def ws_url() -> str:
    u = urlsplit(CDP)
    ip = socket.gethostbyname(u.hostname)  # Chrome refuses a debugging request whose Host is a name
    async with httpx.AsyncClient(timeout=10) as c:
        return (await c.get(f"http://{ip}:{u.port or 9222}/json/version")).json()["webSocketDebuggerUrl"]


class Tab:
    """One background tab in Ed's server browser, opened through the debug port. It only navigates to fixed
    app.ahrefs.com addresses and listens to the data Ahrefs' own page downloads; it never clicks, types or
    sends anything itself."""

    async def __aenter__(self):
        self.ws = await websockets.connect(await ws_url(), max_size=64 * 1024 * 1024, open_timeout=10)
        self.n, self.waiting, self.reqs, self.done = 0, {}, {}, []
        self.task = asyncio.create_task(self._read())
        self.tid = (await self.send("Target.createTarget", {"url": "about:blank", "background": True}))["targetId"]
        self.sid = (await self.send("Target.attachToTarget", {"targetId": self.tid, "flatten": True}))["sessionId"]
        await self.send("Network.enable", {"maxResourceBufferSize": 16 * 1024 * 1024, "maxTotalBufferSize": 64 * 1024 * 1024}, self.sid)
        return self

    async def __aexit__(self, *a):
        try:
            await self.send("Target.closeTarget", {"targetId": self.tid})
        finally:
            self.task.cancel()
            await self.ws.close()

    async def _read(self):
        async for raw in self.ws:
            m = json.loads(raw)
            if "id" in m and m["id"] in self.waiting:
                self.waiting.pop(m["id"]).set_result(m)
                continue
            meth, p = m.get("method"), m.get("params", {})
            if meth == "Network.requestWillBeSent" and "/v4/" in p.get("request", {}).get("url", ""):
                r = p["request"]
                self.reqs[p["requestId"]] = (r["url"].split("/v4/", 1)[1].split("?", 1)[0], r.get("postData") or "")
            elif meth == "Network.loadingFinished" and p.get("requestId") in self.reqs:
                self.done.append(p["requestId"])

    async def send(self, method, params=None, sid=None):
        self.n += 1
        f = asyncio.get_running_loop().create_future()
        self.waiting[self.n] = f
        msg = {"id": self.n, "method": method, "params": params or {}}
        if sid:
            msg["sessionId"] = sid
        await self.ws.send(json.dumps(msg))
        r = await asyncio.wait_for(f, 60)
        if "error" in r:
            raise RuntimeError(r["error"].get("message", "browser error"))
        return r.get("result", {})

    async def open(self, url, wants, secs=60, match=None):
        """Go to `url` and return {name: parsed JSON} for the Ahrefs data calls named in `wants`."""
        assert url.startswith("https://app.ahrefs.com/")
        self.reqs.clear(); self.done.clear()
        await self.send("Page.navigate", {"url": url}, self.sid)
        got, seen = {}, set()
        for _ in range(secs):
            await asyncio.sleep(1)
            for rid in list(self.done):
                if rid in seen:
                    continue
                seen.add(rid)
                name, post = self.reqs[rid]
                if name in wants and (not match or match(name, post)):
                    try:
                        body = (await self.send("Network.getResponseBody", {"requestId": rid}, self.sid)).get("body", "")
                        got[name] = json.loads(body)
                    except Exception:
                        pass
            if all(w in got for w in wants):
                break
        href = (await self.send("Runtime.evaluate", {"expression": "location.href", "returnByValue": True}, self.sid))["result"].get("value", "")
        return got, href


def ok(v):
    """Ahrefs wraps answers as ["Ok", {...}]."""
    return v[1] if isinstance(v, list) and len(v) == 2 and v[0] == "Ok" else v


def cell(v):
    """Unwrap a table value like ["Option", ["Url", "https://..."]] to its plain value."""
    while isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
        if v[0] in ("Option", "Some"):
            v = v[1]
        elif v[0] == "List":
            return [cell(x) for x in v[1]]
        else:
            return v[1]
    return None if v in (["None"], "None") else v


LEVEL = {"critical": 0, "error": 0, "warning": 1, "notice": 2}


async def read_site(site: str, pid: int, fast: bool) -> dict:
    pause = (lambda: 2) if fast else (lambda: random.uniform(8, 30))
    out = {"site": site, "project": pid}
    async with Tab() as t:
        base = f"https://app.ahrefs.com/site-audit/{int(pid)}/"
        got, href = await t.open(base + "overview", ["saGetProjectIssues", "saGetCountsByIssues", "saCrawlsHealthscore", "saCrawls"])
        if not href.startswith("https://app.ahrefs.com/"):
            return {"site": site, "signed_out": True}
        crawls = (ok(got.get("saCrawls")) or {}).get("crawls") or []
        done = [c for c in crawls if (c.get("status") or [""])[0] == "Completed"]
        out["crawling"] = bool(crawls) and (crawls[-1].get("status") or [""])[0] != "Completed"
        out["last_crawl"] = done[-1].get("finished") if done else None
        hs = (ok(got.get("saCrawlsHealthscore")) or {}).get("healthscores") or []
        out["health"] = round(hs[-1][1]) if hs and hs[-1][1] is not None else None
        counts = {}
        for iid, series in (got.get("saGetCountsByIssues") or []):
            if series:
                counts[iid] = series[-1][1]
        issues = []
        allp = [((it.get("issue") or {}).get("props") or {}) for it in got.get("saGetProjectIssues") or []]
        dup = {n for n in [p.get("name") for p in allp] if [q.get("name") for q in allp].count(n) > 1}
        for it in got.get("saGetProjectIssues") or []:
            i = it.get("issue", {})
            pr = i.get("props", {})
            n = counts.get(i.get("issue_id"))
            if not n:
                continue
            md = lambda x: x[1] if isinstance(x, list) and len(x) == 2 else (x or "")
            issues.append({"id": i.get("issue_id"), "name": pr.get("name", "") + (" (not indexable)" if pr.get("name") in dup and pr.get("is_indexable") is False else ""),
                           "level": pr.get("level"), "group": pr.get("typ"), "pages": n,
                           "filter_id": (pr.get("pages_descr") or {}).get("filter_id"),
                           "columns": ",".join(f[1] for f in (pr.get("pages_descr") or {}).get("fields") or []
                                               if isinstance(f, list) and len(f) == 2 and f[0] == "Simple" and isinstance(f[1], str)),
                           "about": md(pr.get("description"))[:600], "how_to_fix": md(pr.get("how_to_fix"))[:800]})
        issues.sort(key=lambda x: (LEVEL.get(x["level"], 3), -x["pages"]))
        out["issues"] = issues
        out["errors"] = sum(x["pages"] for x in issues if LEVEL.get(x["level"]) == 0)
        out["warnings"] = sum(x["pages"] for x in issues if x["level"] == "warning")
        out["notices"] = sum(x["pages"] for x in issues if x["level"] == "notice")

        # the page list for the 10 most important issues (critical first, then the most pages)
        for x in issues[:10]:
            if not x["filter_id"]:
                continue
            await asyncio.sleep(pause())
            fid = x["filter_id"]
            cols = ("columns=" + quote(x["columns"], safe="") + "&") if x.get("columns") else ""
            got, _ = await t.open(f"{base}data-explorer?{cols}filterId={fid}&issueId={x['id']}", ["saDeTable"], 45,
                                  match=lambda name, post: fid in post)
            tb = ok(got.get("saDeTable")) or {}
            table = tb.get("table") or {}
            heads = [h[1] if isinstance(h, list) else h for h in table.get("headers") or []]
            rows = []
            for r in (table.get("rows") or [])[:50]:
                vals = dict(zip(heads, [cell(v) for v in r.get("values") or []]))
                page = vals.get("url")
                if not page:
                    continue
                isurl = lambda u: isinstance(u, str) and u.startswith(("http://", "https://"))
                rel = {k: v for k, v in vals.items() if k != "url" and isurl(v)}
                for k, v in vals.items():  # lists of links, e.g. the broken links a page has (items may be [url, status])
                    if isinstance(v, list) and v:
                        us = [u if isurl(u) else next((w for w in u if isurl(w)), None) if isinstance(u, list) else None for u in v]
                        us = [u for u in us if u]
                        if us:
                            rel[k] = us[0] if len(us) == 1 else us[:5]
                rows.append({"url": page, **({"related": rel} if rel else {})})
            x["page_list"] = rows
            x["page_list_total"] = tb.get("total")
            log("  issue pages", site, x["name"], len(rows))

        await asyncio.sleep(pause())
        got, href = await t.open(f"https://app.ahrefs.com/site-explorer/overview?mode=subdomains&target={quote(site)}",
                                 ["seGetMetrics", "seBacklinksStats", "seGetDomainRating"])
        m, b, d = ok(got.get("seGetMetrics")) or {}, ok(got.get("seBacklinksStats")) or {}, ok(got.get("seGetDomainRating")) or {}
        v = lambda o, *ks: (lambda r: r.get("value") if isinstance(r, dict) else r)(
            __import__("functools").reduce(lambda a, k: (a or {}).get(k) if isinstance(a, dict) else None, ks, o))
        out["explorer"] = {"dr": v(d, "domainRating"), "ahrefs_rank": v(d, "ahrefsRank"),
                           "backlinks": v(b, "backlinks", "current"), "backlinks_all_time": (b.get("backlinks") or {}).get("all_time"),
                           "refdomains": v(b, "refdomains", "current"), "refdomains_all_time": (b.get("refdomains") or {}).get("all_time"),
                           "organic_keywords": v(m, "organic", "keywords"), "organic_top3": v(m, "organic", "keywords1_3"),
                           "organic_traffic": v(m, "organic", "traffic")}
    return out


async def run_once():
    os.makedirs(OUT, exist_ok=True)
    fast = "--fast" in sys.argv
    status = {"run_at": datetime.now(timezone.utc).isoformat(), "version": 2, "sites": {}, "signed_out": False}
    for i, (site, pid) in enumerate(SITES):
        site = site.strip()
        try:
            r = await read_site(site, int(pid), fast)
        except Exception as e:
            r = {"site": site, "error": f"{type(e).__name__}: {e}"[:200]}
        if r.get("signed_out"):
            status["signed_out"] = True
        with open(os.path.join(OUT, f"{site}__data.json.tmp"), "w") as f:
            json.dump(r, f, indent=1)
        os.replace(os.path.join(OUT, f"{site}__data.json.tmp"), os.path.join(OUT, f"{site}__data.json"))
        status["sites"][site] = {"ok": "error" not in r and not r.get("signed_out"), "error": r.get("error"),
                                 "issues": len(r.get("issues") or []), "health": r.get("health")}
        log("read", site, status["sites"][site])
        if status["signed_out"]:
            break
        if i < len(SITES) - 1:
            await asyncio.sleep(3 if fast else random.uniform(30, 120))  # a person's pace, not a robot's
    with open(os.path.join(OUT, "status.json.tmp"), "w") as f:
        json.dump(status, f, indent=1)
    os.replace(os.path.join(OUT, "status.json.tmp"), os.path.join(OUT, "status.json"))


def load_next():
    try:
        return datetime.fromisoformat(open(STATE).read().strip())
    except Exception:
        return None


def save_next(t):
    with open(STATE, "w") as f:
        f.write(t.isoformat())


async def main():
    if "--now" in sys.argv:
        await run_once()
        return
    os.makedirs(OUT, exist_ok=True)
    nxt = load_next()
    if not nxt:
        nxt = next_window(datetime.now(TZ))
        save_next(nxt)
    log("next Ahrefs read:", nxt.astimezone(TZ).strftime("%a %b %d %I:%M %p"))
    while True:
        now = datetime.now(TZ)
        if now >= nxt:
            if now - nxt < timedelta(hours=12):  # skip a time missed long ago (server was off)
                await run_once()
            nxt = next_window(datetime.now(TZ) + timedelta(days=3))  # next week's Monday-Wednesday
            save_next(nxt)
            log("next Ahrefs read:", nxt.astimezone(TZ).strftime("%a %b %d %I:%M %p"))
        await asyncio.sleep(min(300, max(5, (nxt - datetime.now(TZ)).total_seconds())))


if __name__ == "__main__":
    asyncio.run(main())
