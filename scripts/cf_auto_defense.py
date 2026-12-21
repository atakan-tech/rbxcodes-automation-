#!/usr/bin/env python3
"""
Automatic Cloudflare targeted bot-defense monitor & mitigator for rbxcodes.online.
Queries Cloudflare GraphQL analytics via GitHub Actions.
- NEVER enables security_level="under_attack" or any site-wide/country-wide challenge.
- Always keeps the baseline targeted shield active (datacenter/hosting ASNs + high threat score).
- Never challenges verified bots (cf.client.bot), search engines, AdSense, AI crawlers,
  RBXCodesHealthCheck, Seobility, social/search referers (YouTube, X, Pinterest, TikTok,
  Instagram, Google, Bing), in-app browsers, or infra/static paths.
- During an active spike, temporarily tightens the targeted shield (lower threat_score
  threshold + offending abusive paths/UAs) and automatically reverts to the baseline
  targeted shield after 60 minutes of calm traffic.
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
DAILY_SPIKE_15M_FLOOR = int(os.environ.get("DAILY_SPIKE_15M_FLOOR", "6000"))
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

SOCIAL_AND_INAPP_EXEMPT = (
    ' and not ('
    'lower(http.referer) contains "youtube.com" or '
    'lower(http.referer) contains "youtu.be" or '
    'lower(http.referer) contains "x.com" or '
    'lower(http.referer) contains "t.co" or '
    'lower(http.referer) contains "twitter.com" or '
    'lower(http.referer) contains "pinterest." or '
    'lower(http.referer) contains "pin.it" or '
    'lower(http.referer) contains "tiktok.com" or '
    'lower(http.referer) contains "instagram.com" or '
    'lower(http.referer) contains "google." or '
    'lower(http.referer) contains "bing.com" or '
    'lower(http.user_agent) contains "youtube" or '
    'lower(http.user_agent) contains "instagram" or '
    'lower(http.user_agent) contains "tiktok" or '
    'lower(http.user_agent) contains "fban" or '
    'lower(http.user_agent) contains "fbav" or '
    'lower(http.user_agent) contains "twitter"'
    ')'
)

INFRA_PATH_EXEMPT = (
    ' and not starts_with(http.request.uri.path, "/api/")'
    ' and not starts_with(http.request.uri.path, "/sitemap")'
    ' and not starts_with(http.request.uri.path, "/assets/")'
    ' and http.request.uri.path ne "/robots.txt"'
    ' and not ends_with(http.request.uri.path, ".txt")'
    ' and not ends_with(http.request.uri.path, ".xml")'
)

DATACENTER_ASNS = (
    "16509 14618 15169 396982 8075 14061 16276 24940 63949 20473 "
    "31898 45102 132203 51167 12876 9009 212238 60781"
)

BASELINE_SHIELD_DESC = (
    "Targeted Shield: Datacenter ASNs & High Threat Score (exempts bots, social/in-app, infra)"
)
WAVE_SHIELD_DESC = (
    "Targeted Shield (WAVE ACTIVE): Datacenter ASNs, Threat Score & Spike Signatures"
)


def build_baseline_expression() -> str:
    return (
        f"{ALLOW_BOTS_GUARD} and "
        f"(ip.geoip.asnum in {{{DATACENTER_ASNS}}} or cf.threat_score ge 25)"
        f"{SOCIAL_AND_INAPP_EXEMPT}{INFRA_PATH_EXEMPT}"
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
            "User-Agent": "RBXCodesAutoDefense/2.0",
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
    return {
        "defense_active": False,
        "active_since": None,
        "last_spike_at": None,
        "last_action": "init",
    }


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


def build_wave_shield_expression(by_path, by_ua) -> str:
    """Build a targeted wave expression: datacenter ASNs + threat_score >= 15 + abusive paths/UAs.
    Never matches entire countries and never challenges allowlisted bots, social/in-app, or infra.
    """
    clauses = [
        f"ip.geoip.asnum in {{{DATACENTER_ASNS}}}",
        "cf.threat_score ge 15",
    ]
    safe_paths = {
        "/", "/de/", "/es/", "/fr/", "/pt/", "/ja/",
        "/robots.txt", "/sitemap.xml", "/llms.txt", "/codes.json",
    }
    added_paths = 0
    for row in by_path:
        p = row.get("dimensions", {}).get("clientRequestPath", "")
        cnt = row.get("count", 0)
        if (
            not p
            or p == "/__counts-snapshot"
            or p.startswith("/assets/")
            or p.startswith("/api/")
            or p.startswith("/sitemap")
            or p in safe_paths
        ):
            continue
        if cnt >= 2500:
            clauses.append(f'http.request.uri.path eq "{esc_wirefilter(p)}"')
            added_paths += 1
            if added_paths >= 2:
                break

    skip_ua_keywords = (
        "bot", "crawler", "spider", "gpt", "claude", "perplexity",
        "anthropic", "openai", "chatgpt", "google", "apple", "meta-",
        "rbxcodeshealthcheck", "seobility",
        "youtube", "instagram", "tiktok", "fban", "fbav", "twitter",
    )
    added_uas = 0
    for row in by_ua:
        ua = row.get("dimensions", {}).get("userAgent", "")
        cnt = row.get("count", 0)
        if not ua or cnt < 3000:
            continue
        low = ua.lower()
        if any(k in low for k in skip_ua_keywords):
            continue
        clauses.append(f'http.user_agent eq "{esc_wirefilter(ua[:180])}"')
        added_uas += 1
        if added_uas >= 2:
            break

    expr = (
        f"{ALLOW_BOTS_GUARD} and ({' or '.join(clauses)})"
        f"{SOCIAL_AND_INAPP_EXEMPT}{INFRA_PATH_EXEMPT}"
    )
    if len(expr) > 3900:
        return build_baseline_expression()
    return expr


def main():
    if not API_TOKEN:
        print("ERROR: CLOUDFLARE_API_TOKEN secret is not set.")
        sys.exit(1)

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    ts = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
    state = load_state()

    # 1. Read current zone security_level & shield rule
    missing_perms = []
    st_sec, res_sec = cf_request("GET", f"/zones/{ZONE_ID}/settings/security_level")
    current_sec = None
    if st_sec == 200 and res_sec.get("success"):
        current_sec = res_sec["result"]["value"]
    else:
        missing_perms.append(f"Zone Settings:Read/Edit (HTTP {st_sec})")

    st_waf, res_waf = cf_request("GET", f"/zones/{ZONE_ID}/rulesets/{WAF_RULESET_ID}")
    shield_enabled = None
    shield_desc = ""
    if st_waf == 200 and res_waf.get("success"):
        for r in res_waf.get("result", {}).get("rules", []):
            if r.get("id") == SHIELD_RULE_ID:
                shield_enabled = bool(r.get("enabled"))
                shield_desc = r.get("description", "")
    else:
        missing_perms.append(f"Zone WAF:Read/Edit (HTTP {st_waf})")

    # Safety guard: NEVER allow under_attack to stay enabled
    reverted_ua_note = ""
    if current_sec == "under_attack" and not DRY_RUN:
        st_fix, body_fix = cf_request(
            "PATCH", f"/zones/{ZONE_ID}/settings/security_level", {"value": "medium"}
        )
        if st_fix == 200 and body_fix.get("success"):
            current_sec = "medium"
            reverted_ua_note = "auto-disabled under_attack->medium; "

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

    by_path, by_ua = [], []
    if st_z == 200 and not res_z.get("errors"):
        z0 = (res_z.get("data", {}).get("viewer", {}).get("zones") or [{}])[0]
        by_path = z0.get("byPath", [])
        by_ua = z0.get("byUA", [])
    else:
        missing_perms.append(f"Zone Analytics:Read (HTTP {st_z}, errors={res_z.get('errors')})")

    seconds_elapsed = max(
        60, (now_utc - now_utc.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    )
    daily_proj = int((req_today / seconds_elapsed) * 86400) if req_today else 0

    print(f"[{ts}] Worker 15m={req_15m} (subreq={subreq_15m}) | Today={req_today} | DailyProj={daily_proj}")
    print(f"Current security_level={current_sec} | shield_enabled={shield_enabled} | dry_run={DRY_RUN}")
    if missing_perms:
        print("MISSING_PERMISSIONS:", "; ".join(missing_perms))

    is_spike = (
        req_15m >= SPIKE_15M_THRESHOLD
        or (
            (req_today >= DAILY_HARD_THRESHOLD or daily_proj >= DAILY_HARD_THRESHOLD)
            and req_15m >= DAILY_SPIKE_15M_FLOOR
        )
    )

    action_taken = "noop"
    details = f"{reverted_ua_note}sec={current_sec}, shield={shield_enabled}"
    if missing_perms:
        details += f" | MISSING PERMS: {', '.join(missing_perms)}"

    if is_spike:
        wave_expr = build_wave_shield_expression(by_path, by_ua)
        if DRY_RUN:
            action_taken = "dry_run_would_tighten_shield"
            details = f"{reverted_ua_note}Would tighten targeted shield (no under_attack; expr_len={len(wave_expr)})"
        else:
            st, body = cf_request(
                "PATCH",
                f"/zones/{ZONE_ID}/rulesets/{WAF_RULESET_ID}/rules/{SHIELD_RULE_ID}",
                {
                    "action": "managed_challenge",
                    "description": WAVE_SHIELD_DESC,
                    "enabled": True,
                    "expression": wave_expr,
                },
            )
            ok = st == 200 and body.get("success")
            action_taken = "targeted_wave_shield" if ok else f"wave_shield_err({st})"
            details = f"{reverted_ua_note}Targeted wave shield active (no under_attack); expr_len={len(wave_expr)}"
            state["defense_active"] = True
            state["active_since"] = state.get("active_since") or ts
            state["last_spike_at"] = now_utc.isoformat()
            state["last_action"] = action_taken
            save_state(state)

    elif (state.get("defense_active") or "WAVE ACTIVE" in shield_desc) and req_15m < CALM_15M_THRESHOLD:
        last_spike_raw = state.get("last_spike_at")
        calm_enough = True
        if last_spike_raw:
            try:
                last_spike_dt = datetime.datetime.fromisoformat(last_spike_raw)
                calm_min = (now_utc - last_spike_dt).total_seconds() / 60.0
                calm_enough = calm_min >= REVERT_AFTER_MINUTES
            except Exception:
                calm_enough = True
        if calm_enough:
            base_expr = build_baseline_expression()
            if DRY_RUN:
                action_taken = "dry_run_would_revert_to_baseline"
                details = f"{reverted_ua_note}Traffic calm >= {REVERT_AFTER_MINUTES}m; would revert to baseline targeted shield"
            else:
                st, body = cf_request(
                    "PATCH",
                    f"/zones/{ZONE_ID}/rulesets/{WAF_RULESET_ID}/rules/{SHIELD_RULE_ID}",
                    {
                        "action": "managed_challenge",
                        "description": BASELINE_SHIELD_DESC,
                        "enabled": True,
                        "expression": base_expr,
                    },
                )
                ok = st == 200 and body.get("success")
                action_taken = "reverted_to_baseline" if ok else f"revert_err({st})"
                details = f"{reverted_ua_note}Traffic calm >= {REVERT_AFTER_MINUTES}m; reverted to baseline targeted shield"
                state["defense_active"] = False
                state["active_since"] = None
                state["last_action"] = action_taken
                save_state(state)

    should_log = (
        action_taken != "noop"
        or bool(reverted_ua_note)
        or DRY_RUN
        or bool(missing_perms)
        or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    )
    if should_log:
        append_log(f"| {ts} | {req_15m:,} | {req_today:,} | {daily_proj:,} | {action_taken} | {details} |")

    print(f"RESULT: action={action_taken} | {details}")


if __name__ == "__main__":
    main()
