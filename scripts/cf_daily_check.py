#!/usr/bin/env python3
"""Daily Cloudflare traffic check for rbxcodes.online (replaces the former bot routine).

Checks yesterday (Europe/Berlin calendar day): total requests + hourly breakdown.
Opens a GitHub issue (German) when day > 80k or any hour > 15k, or a reminder
on/after 2027-01-16 to switch the plan back to Free. Otherwise silent.
"""
import datetime, json, os, pathlib, sys, urllib.request, urllib.error
from zoneinfo import ZoneInfo

API_TOKEN = os.environ["CLOUDFLARE_API_TOKEN"]
ZONE_ID = os.environ.get("CLOUDFLARE_ZONE_ID", "72d3cbcc71219e378b16591defda5f42")
FORCE = os.environ.get("FORCE_ALERT", "false").lower() == "true"
DAY_LIMIT, HOUR_LIMIT = 80000, 15000
REMIND_FROM = datetime.date(2027, 1, 16)
BERLIN = ZoneInfo("Europe/Berlin")
ROOT = pathlib.Path(__file__).resolve().parent.parent
LOG = ROOT / "reports" / "cf-daily-check.md"
STATE = ROOT / "reports" / "cf-defense-state.json"
DEFLOG = ROOT / "reports" / "cf-defense-log.md"
OUT = pathlib.Path(os.environ.get("ISSUE_OUT", "/tmp/cf_issue.md"))


def gql(q):
    req = urllib.request.Request("https://api.cloudflare.com/client/v4/graphql",
        data=json.dumps({"query": q}).encode(), method="POST",
        headers={"Authorization": f"Bearer {API_TOKEN}", "Content-Type": "application/json",
                 "User-Agent": "RBXCodesDailyCheck/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        sys.exit(f"GraphQL HTTP {e.code}: {e.read()[:300]!r}")
    if res.get("errors"):
        sys.exit(f"GraphQL errors: {json.dumps(res['errors'])[:500]}")
    return res["data"]["viewer"]["zones"][0]


def iso(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hourly(start, end):
    z = gql(f"""{{ viewer {{ zones(filter: {{zoneTag: "{ZONE_ID}"}}) {{
      httpRequests1hGroups(limit: 100, filter: {{datetime_geq: "{iso(start)}", datetime_lt: "{iso(end)}"}},
        orderBy: [datetime_ASC]) {{ dimensions {{ datetime }} sum {{ requests }} }} }} }} }}""")
    return [(g["dimensions"]["datetime"], g["sum"]["requests"]) for g in z["httpRequests1hGroups"]]


def top(start, end):
    f = f'{{datetime_geq: "{iso(start)}", datetime_lt: "{iso(end)}"}}'
    z = gql(f"""{{ viewer {{ zones(filter: {{zoneTag: "{ZONE_ID}"}}) {{
      p: httpRequestsAdaptiveGroups(limit: 5, filter: {f}, orderBy: [count_DESC]) {{ count dimensions {{ clientRequestPath }} }}
      c: httpRequestsAdaptiveGroups(limit: 5, filter: {f}, orderBy: [count_DESC]) {{ count dimensions {{ clientCountryName }} }}
      a: httpRequestsAdaptiveGroups(limit: 5, filter: {f}, orderBy: [count_DESC]) {{ count dimensions {{ clientAsn clientASNDescription }} }}
    }} }} }}""")
    fmt = lambda rows, k: ", ".join(f"{' '.join(str(r['dimensions'][x]) for x in k)} ({r['count']:,})" for r in rows) or "–"
    return fmt(z["p"], ["clientRequestPath"]), fmt(z["c"], ["clientCountryName"]), fmt(z["a"], ["clientAsn", "clientASNDescription"])


def n(x):
    return f"{x:,}".replace(",", ".")


def main():
    today = datetime.datetime.now(BERLIN).date()
    day = today - datetime.timedelta(days=1)
    start = datetime.datetime.combine(day, datetime.time(), BERLIN)
    end = datetime.datetime.combine(today, datetime.time(), BERLIN)
    hours = hourly(start, end)
    total = sum(h for _, h in hours)
    peak_t, peak = max(hours, key=lambda x: x[1]) if hours else ("", 0)
    peak_local = datetime.datetime.fromisoformat(peak_t.replace("Z", "+00:00")).astimezone(BERLIN).strftime("%H:00") if peak_t else "–"
    over_hours = [(t, h) for t, h in hours if h > HOUR_LIMIT]
    alarm = total > DAY_LIMIT or bool(over_hours)
    remind = today >= REMIND_FROM
    status = "ALARM" if alarm else "ok"
    if FORCE:
        status += " (Test)"
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if not LOG.exists():
        LOG.write_text("# Cloudflare-Tagescheck (rbxcodes.online)\n\n| Tag (Berlin) | Requests | Spitzenstunde | Status |\n|---|---:|---|---|\n")
    with LOG.open("a") as f:
        f.write(f"| {day} | {n(total)} | {peak_local} ({n(peak)}) | {status} |\n")
    print(f"{day}: total={total} peak={peak} at {peak_local} alarm={alarm} remind={remind} force={FORCE}")

    body, title = [], None
    if alarm or FORCE:
        title = f"⚠️ Cloudflare-Alarm: {day.strftime('%d.%m.%Y')}" + (" (TEST)" if FORCE and not alarm else "")
        if FORCE and not alarm:
            body.append("> **Testalarm** (manuell ausgelöst). Die Werte unten sind echt, aber unter den Grenzwerten.\n")
        body.append(f"**Requests am {day.strftime('%d.%m.%Y')} (Berliner Zeit):** {n(total)} (Grenze {n(DAY_LIMIT)}, normal ca. 23.000)")
        body.append(f"**Spitzenstunde:** {peak_local} Uhr mit {n(peak)} Requests (Grenze {n(HOUR_LIMIT)} pro Stunde)")
        if over_hours:
            body.append(f"**Stunden über {n(HOUR_LIMIT)}:** {len(over_hours)}")
        spike_s = datetime.datetime.fromisoformat((peak_t or iso(start)).replace("Z", "+00:00"))
        try:
            p, c, a = top(spike_s, spike_s + datetime.timedelta(hours=1))
            body += ["", f"**Top in der Spitzenstunde:**", f"- Pfade: {p}", f"- Länder: {c}", f"- ASNs: {a}"]
        except SystemExit as e:
            body.append(f"\n(Top-Liste nicht abrufbar: {e})")
        body += ["", "**Stündlich (Berliner Zeit):**", "", "| Stunde | Requests |", "|---|---:|"]
        for t, h in hours:
            lt = datetime.datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(BERLIN).strftime("%H:00")
            body.append(f"| {lt} | {n(h)}{' ⚠️' if h > HOUR_LIMIT else ''} |")
        st = json.loads(STATE.read_text()) if STATE.exists() else {}
        body += ["", "**Auto-Abwehr:**", f"- Notfall-Schutz aktiv: {'ja' if st.get('defense_active') else 'nein'}",
                 f"- Letzte Aktion: {st.get('last_action', '–')}, letzter Spike: {st.get('last_spike_at') or '–'}"]
        if DEFLOG.exists():
            acts = [l for l in DEFLOG.read_text().splitlines() if l.startswith("|") and day.isoformat() in l and "ENABLE" in l.upper()]
            body.append(f"- Schutz am {day.strftime('%d.%m.')} ausgelöst: {'ja (' + str(len(acts)) + 'x)' if acts else 'nein'}")
    if remind:
        title = title or f"🔔 Cloudflare-Plan zurück auf Free: {today.strftime('%d.%m.%Y')}"
        last = [l for l in LOG.read_text().splitlines() if l.startswith("| 20")][-7:]
        body += ["", "### Erinnerung: Cloudflare-Plan", "Der Plan kann jetzt zurück auf **Free**. Er muss **vor dem 17.01.2027** wieder auf Free stehen.",
                 "", "Letzte Tage:", "", "| Tag | Requests | Spitzenstunde | Status |", "|---|---:|---|---|"] + last
    if title:
        body.append("\n_Automatisch erstellt vom Workflow cf-daily-check._")
        OUT.write_text("\n".join(body) + "\n")
        gh_out = os.environ.get("GITHUB_OUTPUT")
        if gh_out:
            with open(gh_out, "a") as f:
                f.write(f"title={title}\n")
        print("Issue:", title)


if __name__ == "__main__":
    main()
