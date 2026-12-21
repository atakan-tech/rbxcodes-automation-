#!/usr/bin/env python3
"""
Automatic Cloudflare layered bot-defense monitor & mitigator for rbxcodes.online.
Queries Cloudflare GraphQL analytics every 10 minutes via GitHub Actions.
- Never blocks verified bots (cf.client.bot), search engines, AdSense, or AI crawlers.
- Activates Security Level "under_attack" + Dynamic Shield WAF rule on real spikes.
- Automatically reverts after 60 minutes of calm traffic.
"""

import datetime
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ZONE_ID = os.environ.get("CLOUDFLARE_ZONE_ID", "72d3cbcc71219e378b16591defda5f42")
ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "46b9eb745aab2c26cdb362cab3bd59c8")
WORKER_NAME = os.environ.get("CLOUDFLARE_WORKER_NAME", "rbx-codes")
WAF_RULESET_ID = os.environ.get("CF_WAF_RULESET_ID", "f468935614484992820f5891cd3ad723")
SHIELD_RULE_ID = os.environ.get("CF_SHIELD_RULE_ID", "ba094afd81094010a9b5ce1844515940")
API_TOKEN = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"

SPIKE_15M_THRESHOLD = int(os.environ.get("SPIKE_15M_THRESHOLD", "15000"))
DAILY_HARD_THRESHOLD = int(os.environ.get("DAILY_HARD_THRESHOLD", "80000"))
CALM_15M_THRESHOLD = int(os.environ.get("CALM_15M_THRESHOLD", "3000"))
REVERT_AFTER_MINUTES = int(os.environ.get("REVERT_AFTER_MINUTES", "60"))

STATE_PATH = Path("reports/cf-defense-state.json")
LOG_PATH = Path("reports/cf-defense-log.md")

ALLOW_BOTS_GUARD = (
    '(not cf.client.bot) and not ('
    'lower(http.user_agent) contains "gptbot" or '
    'lower(http.user_agent) contains "oai-searchbot" or '
    'lower(http.user_agent) contains "chatgpt-user" or '
    'lower(http.user_agent) contains "claudebot" or '
    'lower(http.user_agent) contains "claude-user" or '
    'lower(http.user_agent) contains "claude-searchbot" or '
    'lower(http.user_agent) contains "anthropic-ai" or '
    'lower(http.user_agent) contains "google-extended" or '
    'lower(http.user_agent) contains "googlebot" or '
    'lower(http.user_agent) contains "mediapartners-google" or '
    'lower(http.user_agent) contains "perplexitybot" or '
    'lower(http.user_agent) contains "perplexity-user" or '
    'lower(http.user_agent) contains "applebot" or '
    'lower(http.user_agent) contains "bingbot" or '
    'lower(http.user_agent) contains "ccbot" or '
    'lower(http.user_agent) contains "meta-externalagent" or '
    'lower(http.user_agent) contains "rbxcodeshealthcheck" or '
    'lower(http.user_agent) contains "seobility"'
    ')'
)


def cf_request(method: str, path: str, payload=None):
    url = f"https://api.cloudflare.com/client/v4{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {API_TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "RBXCodesAutoDefense/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw[:400]}
        return e.code, body


def load_state():
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"defense_active": False, "active_since": None, "last_spike_at": None, "last_action": "init"}


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def append_log(line: str):
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not LOG_PATH.exists():
        LOG_PATH.write_text(
            "# Cloudflare Auto-Defense Log (rbxcodes.online)\n\n"
            "| Timestamp (UTC) | Worker 15m | Worker Today | Daily Proj | Action | Details |\n"
            "|---|---:|---:|---:|---|---|\n",
            encoding="utf-8",
        )
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def esc_wirefilter(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"')


def query_analytics(now_utc: datetime.datetime):
    since_15m = (now_utc - datetime.timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
    day_start = now_utc.strftime("%Y-%m-%dT00:00:00Z")
    now_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    q_workers = f"""{{
      viewer {{
        accounts(filter: {{accountTag: "{ACCOUNT_ID}"}}) {{
          last15m: workersInvocationsAdaptive(
            limit: 10,
            filter: {{ datetime_geq: "{since_15m}", datetime_leq: "{now_iso}", scriptName: "{WORKER_NAME}" }}
          ) {{ sum {{ requests subrequests errors }} }}
          today: workersInvocationsAdaptive(
            limit: 10,
            filter: {{ datetime_geq: "{day_start}", datetime_leq: "{now_iso}", scriptName: "{WORKER_NAME}" }}
          ) {{ sum {{ requests subrequests errors }} }}
        }}
      }}
    }}"""

    q_zone = f"""{{
      viewer {{
        zones(filter: {{zoneTag: "{ZONE_ID}"}}) {{
          byPath: httpRequestsAdaptiveGroups(
            limit: 10,
            filter: {{ datetime_geq: "{since_15m}", datetime_leq: "{now_iso}", clientRequestHTTPHost: "rbxcodes.online" }},
            orderBy: [count_DESC]
          ) {{ count dimensions {{ clientRequestPath edgeResponseStatus }} }}
          byCountry: httpRequestsAdaptiveGroups(
            limit: 10,
            filter: {{ datetime_geq: "{since_15m}", datetime_leq: "{now_iso}", clientRequestHTTPHost: "rbxcodes.online" }},
            orderBy: [count_DESC]
          ) {{ count dimensions {{ clientCountryName }} }}
          byUA: httpRequestsAdaptiveGroups(
            limit: 10,
            filter: {{ datetime_geq: "{since_15m}", datetime_leq: "{now_iso}", clientRequestHTTPHost: "rbxcodes.online" }},
            orderBy: [count_DESC]
          ) {{ count dimensions {{ userAgent }} }}
        }}
      }}
    }}"""

    st_w, res_w = cf_request("POST", "/graphql", {"query": q_workers})
    st_z, res_z = cf_request("POST", "/graphql", {"query": q_zone})
    return (st_w, res_w), (st_z, res_z)


# Paths our own GitHub/Cloudflare automation and crawlers must always reach (never challenge).
INFRA_PATH_EXEMPT = (
    ' and not starts_with(http.request.uri.path, "/api/")'
    ' and not starts_with(http.request.uri.path, "/sitemap")'
    ' and http.request.uri.path ne "/robots.txt"'
    ' and not ends_with(http.request.uri.path, ".txt")'
    ' and not ends_with(http.request.uri.path, ".xml")'
)


def build_shield_expression(by_path, by_country, by_ua):
    clauses = []
    safe_paths = {"/", "/robots.txt", "/sitemap.xml", "/llms.txt", "/codes.json"}
    for row in by_path:
        p = row.get("dimensions", {}).get("clientRequestPath", "")
        cnt = row.get("count", 0)
        if not p or p == "/__counts-snapshot" or p.startswith("/assets/") or p in safe_paths:
            continue
        if cnt >= 1500:
            clauses.append(f'http.request.uri.path eq "{esc_wirefilter(p)}"')
            if len(clauses) >= 3:
                break

    bot_keywords = (
        "bot", "crawler", "spider", "gpt", "claude", "perplexity",
        "anthropic", "openai", "chatgpt", "google", "apple", "meta-", "rbxcodeshealthcheck", "seobility",
    )
    for row in by_ua:
        ua = row.get("dimensions", {}).get("userAgent", "")
        cnt = row.get("count", 0)
        if not ua or cnt < 2000:
            continue
        low = ua.lower()
        if any(k in low for k in bot_keywords):
            continue
        clauses.append(f'http.user_agent eq "{esc_wirefilter(ua[:180])}"')
        if len(clauses) >= 5:
            break

    total_c = sum(r.get("count", 0) for r in by_country) or 1
    for row in by_country:
        cc = row.get("dimensions", {}).get("clientCountryName", "")
        cnt = row.get("count", 0)
        if cc and cnt >= 5000 and (cnt / total_c) >= 0.45:
            clauses.append(f'ip.src.country eq "{esc_wirefilter(cc)}"')
            break

    if not clauses:
        return f'{ALLOW_BOTS_GUARD} and not starts_with(http.request.uri.path, "/assets/") and http.request.uri.path ne "/robots.txt" and not starts_with(http.request.uri.path, "/sitemap")'
    return f'{ALLOW_BOTS_GUARD} and ({" or ".join(clauses)}){INFRA_PATH_EXEMPT}'


def main():
    if not API_TOKEN:
        print("ERROR: CLOUDFLARE_API_TOKEN secret is not set.")
        sys.exit(1)

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    ts = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
    state = load_state()

    # 1. Probe permissions & read current zone/WAF state
    missing_perms = []
    st_sec, res_sec = cf_request("GET", f"/zones/{ZONE_ID}/settings/security_level")
    current_sec = None
    if st_sec == 200 and res_sec.get("success"):
        current_sec = res_sec["result"]["value"]
    else:
        missing_perms.append(f"Zone Settings:Read/Edit (HTTP {st_sec})")

    st_waf, res_waf = cf_request("GET", f"/zones/{ZONE_ID}/rulesets/{WAF_RULESET_ID}")
    shield_enabled = None
    if st_waf == 200 and res_waf.get("success"):
        for r in res_waf.get("result", {}).get("rules", []):
            if r.get("id") == SHIELD_RULE_ID:
                shield_enabled = bool(r.get("enabled"))
    else:
        missing_perms.append(f"Zone WAF:Read/Edit (HTTP {st_waf})")

    # 2. Query GraphQL Analytics
    (st_w, res_w), (st_z, res_z) = query_analytics(now_utc)
    req_15m = subreq_15m = req_today = 0
    if st_w == 200 and not res_w.get("errors"):
        acc = (res_w.get("data", {}).get("viewer", {}).get("accounts") or [{}])[0]
        req_15m = sum(x["sum"]["requests"] for x in acc.get("last15m", []))
        subreq_15m = sum(x["sum"]["subrequests"] for x in acc.get("last15m", []))
        req_today = sum(x["sum"]["requests"] for x in acc.get("today", []))
    else:
        missing_perms.append(f"Account Analytics:Read (HTTP {st_w}, errors={res_w.get('errors')})")

    by_path, by_country, by_ua = [], [], []
    if st_z == 200 and not res_z.get("errors"):
        z0 = (res_z.get("data", {}).get("viewer", {}).get("zones") or [{}])[0]
        by_path = z0.get("byPath", [])
        by_country = z0.get("byCountry", [])
        by_ua = z0.get("byUA", [])
    else:
        missing_perms.append(f"Zone Analytics:Read (HTTP {st_z}, errors={res_z.get('errors')})")

    seconds_elapsed = max(60, (now_utc - now_utc.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds())
    daily_proj = int((req_today / seconds_elapsed) * 86400) if req_today else 0

    print(f"[{ts}] Worker 15m={req_15m} (subreq={subreq_15m}) | Today={req_today} | DailyProj={daily_proj}")
    print(f"Current security_level={current_sec} | shield_enabled={shield_enabled} | dry_run={DRY_RUN}")
    if missing_perms:
        print("MISSING_PERMISSIONS:", "; ".join(missing_perms))

    is_spike = (
        req_15m >= SPIKE_15M_THRESHOLD
        or ((req_today >= DAILY_HARD_THRESHOLD or daily_proj >= DAILY_HARD_THRESHOLD) and req_15m >= CALM_15M_THRESHOLD)
    )

    action_taken = "noop"
    details = f"sec={current_sec}, shield={shield_enabled}"
    if missing_perms:
        details += f" | MISSING PERMS: {', '.join(missing_perms)}"

    if is_spike:
        shield_expr = build_shield_expression(by_path, by_country, by_ua)
        top_c = ", ".join(f"{r['dimensions']['clientCountryName']}:{r['count']}" for r in by_country[:3])
        if DRY_RUN:
            action_taken = "dry_run_would_mitigate"
            details = f"Would set under_attack & enable shield ({top_c})"
        else:
            errs = []
            if current_sec != "under_attack":
                st, body = cf_request("PATCH", f"/zones/{ZONE_ID}/settings/security_level", {"value": "under_attack"})
                if st != 200 or not body.get("success"):
                    errs.append(f"sec_level:{st}")
            st, body = cf_request(
                "PATCH",
                f"/zones/{ZONE_ID}/rulesets/{WAF_RULESET_ID}/rules/{SHIELD_RULE_ID}",
                {
                    "action": "managed_challenge",
                    "description": "Auto-Defense Dynamic Shield (ACTIVE - managed by cf-auto-defense.yml)",
                    "enabled": True,
                    "expression": shield_expr,
                },
            )
            if st != 200 or not body.get("success"):
                errs.append(f"waf_shield:{st}")
            action_taken = "mitigate_activated" if not errs else f"mitigate_partial({','.join(errs)})"
            details = f"Top countries: {top_c}; expr_len={len(shield_expr)}"
            state["defense_active"] = True
            state["active_since"] = state.get("active_since") or ts
            state["last_spike_at"] = now_utc.isoformat()
            state["last_action"] = action_taken
            save_state(state)
    elif (state.get("defense_active") or current_sec == "under_attack" or shield_enabled) and req_15m < CALM_15M_THRESHOLD:
        last_spike_iso = state.get("last_spike_at")
        calm_enough = True
        if last_spike_iso:
            try:
                elapsed_min = (now_utc - datetime.datetime.fromisoformat(last_spike_iso)).total_seconds() / 60.0
                calm_enough = elapsed_min >= REVERT_AFTER_MINUTES
            except Exception:
                calm_enough = True
        if calm_enough:
            if DRY_RUN:
                action_taken = "dry_run_would_revert"
                details = "Traffic calm >= 60m; would revert to medium & disable shield"
            else:
                errs = []
                if current_sec == "under_attack":
                    st, body = cf_request("PATCH", f"/zones/{ZONE_ID}/settings/security_level", {"value": "medium"})
                    if st != 200 or not body.get("success"):
                        errs.append(f"sec_level:{st}")
                if shield_enabled:
                    st, body = cf_request(
                        "PATCH",
                        f"/zones/{ZONE_ID}/rulesets/{WAF_RULESET_ID}/rules/{SHIELD_RULE_ID}",
                        {
                            "action": "managed_challenge",
                            "description": "Auto-Defense Dynamic Shield (managed by cf-auto-defense.yml)",
                            "enabled": False,
                            "expression": '(not cf.client.bot) and (http.request.uri.path eq "/__auto_defense_placeholder__")',
                        },
                    )
                    if st != 200 or not body.get("success"):
                        errs.append(f"waf_shield:{st}")
                action_taken = "auto_reverted" if not errs else f"revert_partial({','.join(errs)})"
                details = "Traffic calm >= 60m; reverted to security_level=medium and disabled dynamic shield"
                state["defense_active"] = False
                state["active_since"] = None
                state["last_action"] = action_taken
                save_state(state)

    should_log = action_taken != "noop" or DRY_RUN or bool(missing_perms) or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    if should_log:
        append_log(f"| {ts} | {req_15m:,} | {req_today:,} | {daily_proj:,} | {action_taken} | {details} |")

    print(f"RESULT: action={action_taken} | {details}")


if __name__ == "__main__":
    main()
