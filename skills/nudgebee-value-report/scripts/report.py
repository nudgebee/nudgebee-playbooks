#!/usr/bin/env python3
"""Nudgebee value report: collect metrics from the database, price them, render an HTML report.

    report.py tenants
    report.py collect --tenant <uuid> [--accounts <uuid,...>] --from YYYY-MM-DD --to YYYY-MM-DD [--tz Area/City] --out metrics.json
    report.py value   metrics.json [--assumptions assumptions.json] --out value.json
    report.py render  metrics.json value.json [--narrative narrative.json] --out report.html
    report.py pdf     report.html --out report.pdf      (needs Chrome, Chromium, Edge or Brave installed)

Standard library only. Database access goes through scripts/nbdb (read-only sessions).
--to is exclusive: --from 2026-12-01 --to 2026-12-17 covers 1-16 December.
"""
import argparse
import datetime as dt
import html
import json
import math
import os
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
SQL_DIR = os.path.join(os.path.dirname(HERE), "sql")
NBDB = os.path.join(HERE, "nbdb")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
MAX_WINDOW_DAYS = 92  # bounds the load the queries put on the database

# Defaults are the product's own (Analytics tab) where it has one; the rest are deliberately conservative.
DEFAULT_ASSUMPTIONS = {
    "engineer_hourly_rate_usd": 30.0,       # product default; replace with the customer's loaded cost
    "manual_rca_minutes": 25.0,             # product default: one engineer investigating one alert by hand
    "triage_minutes_per_alert": 5.0,        # open an alert, decide it is noise, close it
    "duplicate_minutes": 1.0,               # glance at a repeat notification of an issue already known
    "fix_research_minutes": 15.0,           # work out the fix commands once the cause is known
    "annualize": True,
}


# ---------------------------------------------------------------- collect

def run_sql_file(name, params):
    """Run one of the report's own queries (a name relative to sql/) through nbdb's read-only session."""
    args = [NBDB, "run", name]
    for k, v in params.items():
        args += ["-v", f"{k}={v}"]
    proc = subprocess.run(args, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"exit {proc.returncode}")
    out = proc.stdout.strip()
    return json.loads(out) if out else None


def error_line(exc):
    """The Postgres ERROR line of a failed query (psql prints context lines after it)."""
    lines = str(exc).splitlines()
    for ln in lines:
        if "ERROR:" in ln:
            return ln.split("ERROR:", 1)[1].strip()[:300]
    return (lines[-1] if lines else str(exc))[:300]


def parse_plan(text):
    try:
        plan = json.loads(text)
    except (TypeError, ValueError):
        return None
    return plan if isinstance(plan, dict) else None


def summarize_plans(rows):
    """Turn raw remediation plans into counts the report can show."""
    out = {"plans": 0, "actions": 0, "fix_actions": 0, "mitigations": 0, "with_command": 0,
           "with_verify": 0, "with_rollback": 0, "confidence_median": None, "by_class": {}, "samples": []}
    confidences = []
    for row in rows or []:
        plan = parse_plan(row.get("plan"))
        if not plan:
            continue
        actions = [a for a in plan.get("actions") or [] if isinstance(a, dict)]
        if not actions:
            continue
        out["plans"] += 1
        cls = row.get("class") or "other"
        out["by_class"][cls] = out["by_class"].get(cls, 0) + 1
        for a in actions:
            out["actions"] += 1
            if a.get("kind") == "mitigation":
                out["mitigations"] += 1
            else:
                out["fix_actions"] += 1
            if a.get("execute_command"):
                out["with_command"] += 1
            if a.get("verify_command"):
                out["with_verify"] += 1
            if a.get("rollback_command"):
                out["with_rollback"] += 1
            c = a.get("confidence")
            if isinstance(c, (int, float)):
                confidences.append(c)
        if len(out["samples"]) < 15:
            first = actions[0]
            out["samples"].append({
                "alert": row.get("title"), "priority": row.get("priority"),
                "root_cause": (plan.get("root_cause") or plan.get("summary") or "")[:400],
                "action": (first.get("title") or first.get("action") or "")[:300],
                "has_command": bool(first.get("execute_command")),
                "confidence": first.get("confidence"),
            })
    if confidences:
        confidences.sort()
        out["confidence_median"] = confidences[len(confidences) // 2]
    out["by_class"] = dict(sorted(out["by_class"].items(), key=lambda kv: -kv[1])[:10])
    return out


def cmd_tenants(_args):
    print(json.dumps(run_sql_file("tenants.sql", {}), indent=2))


def cmd_collect(args):
    if not UUID_RE.match(args.tenant):
        sys.exit("--tenant must be a tenant id (uuid); run `report.py tenants`")
    tenant_accounts = run_sql_file("accounts.sql", {"tenant": args.tenant}) or []
    include_unscoped = "false"
    if args.accounts:
        accounts = [a.strip() for a in args.accounts.split(",") if a.strip()]
        outside = [a for a in accounts if a not in tenant_accounts]
        if outside:
            sys.exit(f"these accounts are not in tenant {args.tenant}: {', '.join(outside)}")
    else:
        accounts = tenant_accounts
        include_unscoped = "true"
    if not accounts or not all(UUID_RE.match(a) for a in accounts):
        sys.exit("no valid accounts in scope")
    d_from, d_to = dt.date.fromisoformat(args.date_from), dt.date.fromisoformat(args.date_to)
    if not d_from < d_to:
        sys.exit("--from must be before --to (--to is exclusive)")
    if (d_to - d_from).days > MAX_WINDOW_DAYS:
        sys.exit(f"the window is limited to {MAX_WINDOW_DAYS} days; run one report per quarter")
    # The window is whole days in the customer's zone; the database stores UTC.
    zone = ZoneInfo(args.tz)
    to_utc = lambda d: dt.datetime.combine(dt.date.fromisoformat(d), dt.time(), zone).astimezone(dt.timezone.utc)
    params = {
        "tenant": args.tenant,
        "accounts": "{" + ",".join(accounts) + "}",
        "from": to_utc(args.date_from).strftime("%Y-%m-%d %H:%M:%S"),
        "to": to_utc(args.date_to).strftime("%Y-%m-%d %H:%M:%S"),
        "tz": args.tz,
        "include_unscoped": include_unscoped,
    }
    metrics, errors, fallbacks = {}, {}, {}
    names = sorted(n for n in os.listdir(SQL_DIR) if re.match(r"^\d\d_.*\.sql$", n))
    if args.examples:
        names.append("examples.sql")
    for name in names:
        key = name[3:-4] if re.match(r"^\d\d_", name) else name[:-4]
        sys.stderr.write(f"collect: {key} ... ")
        sys.stderr.flush()
        try:
            metrics[key] = run_sql_file(name, params)
            sys.stderr.write("ok\n")
        except Exception as exc:  # an older schema lacks a table/column: keep going, report it
            reason = error_line(exc)
            if os.path.exists(os.path.join(SQL_DIR, "legacy", name)):
                try:
                    metrics[key] = run_sql_file(f"legacy/{name}", params)
                    fallbacks[key] = reason
                    sys.stderr.write("ok (older version: approximate)\n")
                    continue
                except Exception as exc2:
                    reason = error_line(exc2)
            errors[key] = reason
            sys.stderr.write("FAILED\n")
    if isinstance(metrics.get("fixes"), dict):
        metrics["fixes"]["plan_summary"] = summarize_plans(metrics["fixes"].pop("plans", []))
    for ex in metrics.get("examples") or []:
        plan = parse_plan(ex.pop("plan", None))
        acts = (plan or {}).get("actions") or []
        ex["root_cause"] = ((plan or {}).get("root_cause") or "")[:500]
        ex["fix"] = (acts[0].get("title") or acts[0].get("action") or "")[:300] if acts and isinstance(acts[0], dict) else ""
    metrics["_errors"] = errors
    metrics["_fallbacks"] = fallbacks
    metrics["_params"] = {k: v for k, v in params.items() if k != "accounts"} | {
        "account_count": len(accounts), "date_from": args.date_from, "date_to": args.date_to}
    with open(args.out, "w") as fh:
        json.dump(metrics, fh, indent=2, default=str)
    sys.stderr.write(f"collect: wrote {args.out}" + (f" ({len(errors)} sections failed: {', '.join(errors)})" if errors else "") + "\n")


# ---------------------------------------------------------------- value

def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else 0.0
    except (TypeError, ValueError):
        return 0.0


def g(m, *path):
    for p in path:
        if not isinstance(m, dict):
            return None
        m = m.get(p)
    return m


def compute_value(metrics, assumptions):
    a = DEFAULT_ASSUMPTIONS | (assumptions or {})
    rate = num(a["engineer_hourly_rate_usd"])
    f = dt.date.fromisoformat(metrics["_params"]["date_from"])
    t = dt.date.fromisoformat(metrics["_params"]["date_to"])
    days = max((t - f).days, 1)
    year = 365.0 / days if a.get("annualize") else None

    completed = num(g(metrics, "investigations", "completed"))
    agent_h = num(g(metrics, "investigations", "agent_seconds")) / 3600
    dup = num(g(metrics, "alerts", "duplicates"))
    supp = num(g(metrics, "alerts", "suppressed"))
    fix_inv = num(g(metrics, "fixes", "investigations_with_fix"))
    avoidable = num(g(metrics, "noise", "avoidable_firings"))
    # Alerts from a tunable rule that also cleared on their own are counted once, under tuning.
    short = max(num(g(metrics, "alerts", "short_self_resolved")) - num(g(metrics, "noise", "tunable_short_firings")), 0)
    ai_cost = g(metrics, "ai_cost", "cost_usd")

    lines = []
    errors = metrics.get("_errors") or {}
    # Which collected sections each value line is computed from: a line whose input failed is shown as missing,
    # never as a confident zero.
    needs = {"rca": ["investigations"], "triage": ["alerts"], "fix_research": ["fixes"], "tuning": ["noise"], "flaps": ["alerts", "noise"]}

    def line(key, label, kind, hours, basis):
        missing = [s for s in needs.get(key, []) if s in errors or metrics.get(s) is None]
        if missing:
            lines.append({"key": key, "label": label, "kind": kind, "hours": 0.0, "usd": 0, "annual_usd": 0 if year else None,
                          "missing": True, "basis": f"not available on this installation's version ({', '.join(missing)})"})
            return
        hours = max(hours, 0.0)
        lines.append({"key": key, "label": label, "kind": kind, "hours": round(hours, 1),
                      "usd": round(hours * rate), "basis": basis,
                      "annual_usd": round(hours * rate * year) if year else None})

    line("rca", "Alert investigations done for your engineers", "delivered",
         completed * num(a["manual_rca_minutes"]) / 60 - agent_h,
         f"{int(completed):,} finished investigations × {a['manual_rca_minutes']:g} min an engineer would spend by hand, "
         f"minus {agent_h:.1f} h of agent run time (the product's own formula)")
    line("triage", "Repeat and suppressed alerts nobody had to open", "delivered",
         (dup * num(a["duplicate_minutes"]) + supp * num(a["triage_minutes_per_alert"])) / 60,
         f"{int(dup):,} repeats × {a['duplicate_minutes']:g} min + {int(supp):,} suppressed × {a['triage_minutes_per_alert']:g} min triage")
    line("fix_research", "Fixes worked out in advance", "delivered",
         fix_inv * num(a["fix_research_minutes"]) / 60,
         f"{int(fix_inv):,} investigations that came with a ready fix plan × {a['fix_research_minutes']:g} min to work it out by hand")
    line("tuning", "Alert-rule tuning Nudgebee has already suggested", "available",
         avoidable * num(a["triage_minutes_per_alert"]) / 60,
         f"{int(avoidable):,} firings the suggested thresholds would have avoided × {a['triage_minutes_per_alert']:g} min triage each")
    line("flaps", "Alerts that cleared themselves within 5 minutes", "available",
         short * num(a["triage_minutes_per_alert"]) / 60,
         f"{int(short):,} alerts fired and cleared in under 5 min with nobody acting and no investigation × {a['triage_minutes_per_alert']:g} min each; "
         f"candidates for auto-close or suppression rules (repeats, suppressed alerts and tunable rules are not counted again)")

    delivered = [x for x in lines if x["kind"] == "delivered"]
    available = [x for x in lines if x["kind"] == "available"]
    tot = lambda xs, k: round(sum(x[k] or 0 for x in xs), 1)

    gap = g(metrics, "speed", "act_gap_median_s")
    rc = g(metrics, "speed", "rc_median_s")
    value = {
        "assumptions": a,
        "days": days,
        "annualize_factor": round(year, 2) if year else None,
        "lines": lines,
        "delivered_hours": tot(delivered, "hours"),
        "delivered_usd": round(tot(delivered, "usd")),
        "delivered_annual_usd": round(tot(delivered, "annual_usd")) if year else None,
        "available_hours": tot(available, "hours"),
        "available_usd": round(tot(available, "usd")),
        "available_annual_usd": round(tot(available, "annual_usd")) if year else None,
        "fte_equivalent": round(tot(delivered, "hours") / (days / 7 * 40), 2),
        "ai_cost_usd": round(num(ai_cost), 2) if ai_cost is not None else None,
        # Investigation value over investigation AI cost only: triage value is left out because its AI cost
        # (background triage conversations) is not in ai_cost.
        "roi_multiple": round(sum(x["usd"] for x in delivered if x["key"] in ("rca", "fix_research")) / num(ai_cost), 1)
                        if num(ai_cost) > 0 else None,
        "missing_lines": [x["key"] for x in lines if x.get("missing")],
        "action_gap_median_s": gap,
        "rc_median_s": rc,
    }
    return value


def cmd_value(args):
    metrics = json.load(open(args.metrics))
    assumptions = json.load(open(args.assumptions)) if args.assumptions else {}
    unknown = set(assumptions) - set(DEFAULT_ASSUMPTIONS)
    if unknown:
        sys.exit(f"unknown assumptions: {', '.join(sorted(unknown))}")
    value = compute_value(metrics, assumptions)
    with open(args.out, "w") as fh:
        json.dump(value, fh, indent=2)
    print(json.dumps({k: value[k] for k in ("delivered_hours", "delivered_usd", "available_hours", "available_usd",
                                             "fte_equivalent", "ai_cost_usd", "roi_multiple")}, indent=2))


# ---------------------------------------------------------------- render

E = html.escape


def dur(seconds):
    if seconds is None:
        return "—"
    s = num(seconds)
    if s < 90:
        return f"{s:.0f} sec"
    if s < 5400:
        return f"{s / 60:.1f} min"
    if s < 172800:
        return f"{s / 3600:.1f} hrs"
    return f"{s / 86400:.1f} days"


def n(x):
    return "—" if x is None else f"{int(round(num(x))):,}"


def usd(x):
    return "—" if x is None else f"${int(round(num(x))):,}"


def pct(a, b):
    return "—" if not num(b) else f"{100 * num(a) / num(b):.0f}%"


def tile(label, value, sub, accent=False):
    return (f'<div class="tile{" accent" if accent else ""}"><div class="tl">{E(label)}</div>'
            f'<div class="tv">{E(value)}</div><div class="ts">{E(sub)}</div></div>')


def hbars(rows, unit=""):
    """rows: [(label, value, note)] -> horizontal bar list (one series, so no legend)."""
    top = max([num(v) for _, v, _ in rows] + [1])
    out = ['<div class="bars">']
    for label, v, note in rows:
        w = max(100 * num(v) / top, 0.6)
        out.append(f'<div class="bar-row" title="{E(label)}: {n(v)}{E(unit)}"><div class="bar-label">{E(label)}</div>'
                   f'<div class="bar-track"><div class="bar-fill" style="width:{w:.1f}%"></div></div>'
                   f'<div class="bar-val">{n(v)}{E(unit)}<span class="bar-note">{E(note or "")}</span></div></div>')
    out.append("</div>")
    return "".join(out)


def daily_chart(rows, key, label):
    if not rows:
        return ""
    W, H, pad_l, pad_b, pad_t = 760, 150, 40, 22, 10
    vals = [num(r.get(key)) for r in rows]
    top = max(vals + [1])
    step = (W - pad_l) / len(rows)
    bw = max(step - 2, 1)
    parts = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="{E(label)} per day">']
    for frac in (0.5, 1.0):
        y = pad_t + (H - pad_b - pad_t) * (1 - frac)
        parts.append(f'<line x1="{pad_l}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>'
                     f'<text x="{pad_l - 6}" y="{y + 4:.1f}" class="axis" text-anchor="end">{n(top * frac)}</text>')
    for i, (r, v) in enumerate(zip(rows, vals)):
        h = (H - pad_b - pad_t) * v / top
        x = pad_l + i * step + 1
        y = H - pad_b - h
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{max(h, 0):.1f}" rx="{min(4, bw / 2):.1f}" class="col">'
                     f'<title>{E(r["day"])}: {n(v)} {E(label)}</title></rect>')
    every = max(len(rows) // 8, 1)
    for i, r in enumerate(rows):
        if i % every == 0:
            parts.append(f'<text x="{pad_l + i * step + step / 2:.1f}" y="{H - 6}" class="axis" text-anchor="middle">{E(r["day"][5:])}</text>')
    parts.append(f'<line x1="{pad_l}" x2="{W}" y1="{H - pad_b}" y2="{H - pad_b}" class="base"/></svg>')
    return "".join(parts)


CSS = """
:root{--ink:#191919;--ink2:#5c5c5c;--ink3:#8a8a8a;--line:#e6e6e6;--bg:#ffffff;--soft:#f6f7f9;--brand:#257de0;--brand-soft:#e8f1fc;--good:#008a17;--warn:#b26b00}
*{box-sizing:border-box}body{margin:0;background:var(--soft);color:var(--ink);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif}
.page{max-width:1040px;margin:0 auto;padding:40px 32px 64px}
header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:2px solid var(--ink);padding-bottom:16px;margin-bottom:28px}
h1{font-size:28px;margin:0 0 4px;letter-spacing:-.01em}h2{font-size:19px;margin:40px 0 6px}h3{font-size:15px;margin:0 0 6px}
.sub{color:var(--ink2)}.small{font-size:13px;color:var(--ink2)}.muted{color:var(--ink3)}
.hero{background:var(--bg);border:1px solid var(--line);border-radius:12px;padding:24px 28px;margin-bottom:20px}
.hero .big{font-size:40px;font-weight:700;letter-spacing:-.02em;color:var(--brand)}
.hero ul{margin:12px 0 0;padding-left:20px}.hero li{margin:4px 0}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:14px 0}
.tile{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.tile.accent{border-color:var(--brand);background:var(--brand-soft)}
.tl{font-size:13px;color:var(--ink2)}.tv{font-size:26px;font-weight:700;margin:2px 0}.ts{font-size:12px;color:var(--ink3)}
.card{background:var(--bg);border:1px solid var(--line);border-radius:12px;padding:18px 22px;margin:12px 0}
table{width:100%;border-collapse:collapse;font-size:14px}th{text-align:left;font-weight:600;color:var(--ink2);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
th,td{padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}td.num,th.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.q{font-weight:600}.def{font-size:12px;color:var(--ink3)}
.bars{display:flex;flex-direction:column;gap:6px}.bar-row{display:grid;grid-template-columns:240px 1fr 190px;gap:10px;align-items:center}
.bar-label{font-size:14px}.bar-track{height:14px;background:var(--soft);border-radius:4px;overflow:hidden}
.bar-fill{height:100%;background:var(--brand);border-radius:0 4px 4px 0}.bar-val{font-variant-numeric:tabular-nums;font-weight:600}
.bar-note{font-weight:400;color:var(--ink3);font-size:12px;margin-left:6px}
.chart{width:100%;height:auto}.chart .grid{stroke:var(--line)}.chart .base{stroke:var(--ink3)}.chart .axis{font-size:11px;fill:var(--ink3)}.chart .col{fill:var(--brand)}
.chart .col:hover{opacity:.75}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.pill{display:inline-block;font-size:11px;font-weight:600;padding:1px 8px;border-radius:10px;background:var(--soft);color:var(--ink2)}
.pill.d{background:#e6f4e8;color:var(--good)}.pill.a{background:#fff3df;color:var(--warn)}
.example{border-left:3px solid var(--brand);padding:4px 0 4px 14px;margin:14px 0}
.example .meta{font-size:12px;color:var(--ink3)}
.reco{display:grid;grid-template-columns:28px 1fr;gap:10px;margin:12px 0}.reco .i{width:24px;height:24px;border-radius:12px;background:var(--brand);color:#fff;font-weight:700;font-size:13px;display:flex;align-items:center;justify-content:center}
.journey{display:grid;grid-template-columns:repeat(6,1fr);position:relative;margin:8px 0 4px}
.journey:before{content:"";position:absolute;left:8%;right:8%;top:9px;height:2px;background:var(--brand)}
.step{position:relative;text-align:center;padding:0 4px}.step .dot{width:20px;height:20px;border-radius:10px;background:var(--brand);border:4px solid var(--bg);box-shadow:0 0 0 2px var(--brand);margin:0 auto 10px;position:relative}
.step.human .dot{background:var(--warn);box-shadow:0 0 0 2px var(--warn)}.step.human .st{color:var(--warn)}
.sn{font-size:13px;font-weight:600}.st{font-size:22px;font-weight:700;color:var(--brand);margin-top:4px}.snote{font-size:11px;color:var(--ink3)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:18px}.chips span{background:var(--soft);border-radius:8px;padding:6px 10px;font-size:13px;color:var(--ink2)}
.meter{height:6px;background:var(--soft);border-radius:3px;margin:6px 0 8px;overflow:hidden}.meter div{height:100%;background:var(--brand);border-radius:3px}
.chart .col.dim{fill:#c9d3df}.legend{display:flex;gap:16px;font-size:12px;color:var(--ink2);margin-top:6px}.legend .sw{display:inline-block;width:10px;height:10px;border-radius:2px;background:var(--brand);margin-right:6px;vertical-align:-1px}.legend .sw.dim{background:#c9d3df}
@media screen and (max-width:760px){.journey{grid-template-columns:1fr 1fr 1fr}.journey:before{display:none}}
footer{margin-top:48px;font-size:12px;color:var(--ink3);border-top:1px solid var(--line);padding-top:14px}
@page{size:A4;margin:12mm}
@media print{html{-webkit-print-color-adjust:exact;print-color-adjust:exact}body{background:#fff;font-size:13px}.page{padding:0;max-width:none}.card,.hero,.tile,.journey,tr{break-inside:avoid}h2,.sub{break-after:avoid}.tv{font-size:22px}.st{font-size:18px}.hero .big{font-size:34px}.bar-row{grid-template-columns:200px 1fr 170px}}
@media screen and (max-width:760px){.tiles{grid-template-columns:1fr 1fr}.two{grid-template-columns:1fr}.bar-row{grid-template-columns:1fr}}
"""


AI_SOURCE_LABELS = {
    "UserInvestigation": "Investigations engineers asked for",
    "Automation": "Automation steps that used the AI",
    "triage_classification": "Alerts triaged (priority, duplicate, noise)",
    "triage_policy_check": "Triage rule checks",
    "incident_analysis": "Incident analyses",
    "pr_lifecycle": "Pull-request follow-ups",
    "InstantNotification": "Alert summaries for notifications",
    "LogQuery": "Questions about logs",
    "webhook_subject_name_extractor": "Incoming alerts mapped to a resource",
}


def ai_label(source):
    return AI_SOURCE_LABELS.get(source) or re.sub(r"(?<=[a-z])(?=[A-Z])|_", " ", source or "other").strip().capitalize()


def meter(label, part, whole, sub):
    p = 100 * num(part) / num(whole) if num(whole) else None
    bar = f"<div class='meter'><div style='width:{p:.0f}%'></div></div>" if p is not None else ""
    return (f"<div class='tile'><div class='tl'>{E(label)}</div><div class='tv'>{'—' if p is None else f'{p:.0f}%'}</div>"
            f"{bar}<div class='ts'>{E(sub)}</div></div>")


def journey(sp, sop, inv, fx, completed):
    """Alert -> picked up -> SOP -> root cause -> fix plan -> cleared, each step with its own typical time."""
    steps = [
        ("Alert arrives", "", None),
        ("Investigation starts", dur(sp.get("pickup_median_s")), "after the alert"),
        ("SOP found", dur(sop.get("find_median_s")) if sop.get("find_measured") else "—", "after the start"),
        ("Root cause ready", dur(sp.get("rc_median_s")), "after the alert"),
        ("Fix plan ready", pct(fx.get("investigations_with_fix"), completed), "of investigations"),
        ("Alert cleared", dur(sp.get("act_gap_median_s")) if sp.get("act_gap_measured") else "—", "after the root cause was ready"),
    ]
    o = ["<div class='journey'>"]
    for i, (name, t, note) in enumerate(steps):
        last = i == len(steps) - 1
        o.append(f"<div class='step{' human' if last else ''}'><div class='dot'></div><div class='sn'>{E(name)}</div>"
                 + (f"<div class='st'>{E(t)}</div><div class='snote'>{E(note)}</div>" if note else "<div class='st'>&nbsp;</div><div class='snote'>&nbsp;</div>")
                 + "</div>")
    o.append("</div>")
    o.append("<div class='chips'>"
             f"<span><b>{dur(sp.get('rc_p90_s'))}</b> — 9 in 10 root causes were ready within this</span>"
             f"<span><b>{dur(inv.get('investigate_median_s'))}</b> — typical time to analyse, start to full report</span>"
             f"<span><b>{n(sop.get('distinct_sops'))}</b> different SOPs from your knowledge base were used</span></div>")
    return "".join(o)


def hour_chart(rows):
    if not rows:
        return ""
    W, H, pad_l, pad_b, pad_t = 760, 150, 40, 22, 10
    vals = [num(r.get("investigations")) for r in rows]
    top = max(vals + [1])
    step = (W - pad_l) / 24
    parts = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="Investigations by hour of day">']
    for frac in (0.5, 1.0):
        y = pad_t + (H - pad_b - pad_t) * (1 - frac)
        parts.append(f'<line x1="{pad_l}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>'
                     f'<text x="{pad_l - 6}" y="{y + 4:.1f}" class="axis" text-anchor="end">{n(top * frac)}</text>')
    for r, v in zip(rows, vals):
        h = int(r["hour"])
        bh = (H - pad_b - pad_t) * v / top
        x = pad_l + h * step + 1
        cls = "col dim" if 9 <= h < 18 else "col"
        parts.append(f'<rect x="{x:.1f}" y="{H - pad_b - bh:.1f}" width="{step - 2:.1f}" height="{max(bh, 0):.1f}" rx="3" class="{cls}">'
                     f'<title>{h:02d}:00–{h:02d}:59 · {n(v)} investigations</title></rect>')
        if h % 3 == 0:
            parts.append(f'<text x="{x + step / 2:.1f}" y="{H - 6}" class="axis" text-anchor="middle">{h:02d}:00</text>')
    parts.append(f'<line x1="{pad_l}" x2="{W}" y1="{H - pad_b}" y2="{H - pad_b}" class="base"/></svg>')
    parts.append("<div class='legend'><span><i class='sw'></i>outside office hours</span><span><i class='sw dim'></i>09:00–18:00</span></div>")
    return "".join(parts)


def render(metrics, value, narrative):
    m, v, nv = metrics, value, narrative or {}
    G = lambda k: m.get(k) or {}
    scope, al, inv, sop, sp, q, fx = G("scope"), G("alerts"), G("investigations"), G("sop"), G("speed"), G("quality"), G("fixes")
    noise, rec, inc, eng, plat, hourly, svc = G("noise"), G("recurring"), G("incidents"), G("engagement"), G("platform"), G("hourly"), G("services")
    ps = fx.get("plan_summary") or {}
    tenant = (scope.get("tenant") or {}).get("name") or "Your organisation"
    f, t = m["_params"]["date_from"], m["_params"]["date_to"]
    last_day = (dt.date.fromisoformat(t) - dt.timedelta(days=1)).isoformat()
    completed = num(inv.get("completed"))
    rated = num(q.get("feedback_helpful")) + num(q.get("feedback_not_helpful"))

    o = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\"><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>Nudgebee impact report — {E(tenant)}</title><style>{CSS}</style></head><body><div class='page'>"]
    o.append(f"<header><div><div class='small'>NUDGEBEE IMPACT REPORT</div><h1>{E(tenant)}</h1>"
             f"<div class='sub'>{E(f)} to {E(last_day)} · {v['days']} days · {n(m['_params'].get('account_count'))} accounts</div></div>"
             f"<div class='small'>Generated {E(scope.get('generated_at') or '')}</div></header>")

    # Hero
    o.append("<section class='hero'>")
    o.append(f"<div class='small'>Engineering time Nudgebee delivered in this period</div>"
             f"<div class='big'>{v['delivered_hours']:,.0f} hours · {usd(v['delivered_usd'])}</div>")
    if v.get("delivered_annual_usd"):
        o.append(f"<div class='small'>≈ {usd(v['delivered_annual_usd'])} a year at this pace · "
                 f"{v['fte_equivalent']:.1f} full-time engineers' worth of alert work</div>")
    if nv.get("headline"):
        o.append(f"<h3 style='margin-top:14px'>{E(nv['headline'])}</h3>")
    if nv.get("summary"):
        o.append("<ul>" + "".join(f"<li>{E(s)}</li>" for s in nv["summary"]) + "</ul>")
    if v.get("missing_lines"):
        o.append(f"<p class='small' style='color:var(--warn)'>Incomplete: part of the value could not be computed on this installation's version "
                 f"({E(', '.join(v['missing_lines']))}); the total above leaves it out.</p>")
    o.append("</section>")

    o.append("<div class='tiles'>")
    o.append(tile("Alerts handled", n(al.get("alerts")), f"{n(al.get('unique_issues'))} distinct issues"))
    o.append(tile("Investigations finished", n(completed), f"{n(inv.get('off_hours'))} outside office hours"))
    o.append(tile("Alert → root cause", dur(sp.get("rc_median_s")), f"typical, across {n(sp.get('rc_measured'))} alerts"))
    o.append(tile("Fixes proposed", n(fx.get("investigations_with_fix")), f"{pct(fx.get('investigations_with_fix'), completed)} of investigations", True))
    o.append("</div>")

    # Journey
    o.append("<h2>From alert to answer</h2><p class='sub'>What happens to a typical alert. Every time is the median of this period.</p>")
    o.append("<div class='card'>" + journey(sp, sop, inv, fx, completed) + "</div>")

    # Quality
    o.append("<h2>How good the answers are</h2><div class='tiles'>")
    o.append(meter("Issues explained", q.get("explained_issues"), q.get("eligible_issues"),
                   f"{n(q.get('explained_issues'))} of {n(q.get('eligible_issues'))} high-severity issues have a root cause"))
    o.append(meter("Followed your SOP", sop.get("followed"), completed,
                   f"{n(sop.get('followed'))} investigations worked from a runbook in your knowledge base"))
    o.append(meter("Cross-checked the evidence", q.get("two_plus_sources"), completed,
                   f"checked 2+ data sources; {n(q.get('checks_median'))} checks in a typical investigation"))
    o.append(meter("Came with a fix", fx.get("investigations_with_fix"), completed,
                   f"{n(ps.get('with_command'))} actions carry the exact command, {n(ps.get('with_rollback'))} a rollback"))
    o.append("</div>")
    if rated >= 20:
        o.append(f"<p class='small'>Engineers rated {n(rated)} investigations; {pct(q.get('feedback_helpful'), rated)} were rated helpful.</p>")
    else:
        o.append(f"<p class='small'>Engineers have rated {n(rated)} investigations so far — too few to quote an accuracy rate. "
                 "A thumbs up or down on each one lets the next report measure it.</p>")

    # Weekly trend
    weekly = m.get("weekly") or []
    if len(weekly) >= 2:
        o.append("<h2>Week by week</h2><div class='card'><table><tr><th>Week of</th><th class='num'>Alerts</th>"
                 "<th class='num'>Investigations</th><th class='num'>Followed an SOP</th><th class='num'>Came with a fix</th></tr>")
        for w in weekly:
            wk = dt.date.fromisoformat(w["week"])
            partial = wk < dt.date.fromisoformat(f) or wk + dt.timedelta(days=7) > dt.date.fromisoformat(t)
            o.append(f"<tr><td>{E(w['week'])}{' <span class=muted>(part week)</span>' if partial else ''}</td>"
                     f"<td class='num'>{n(w.get('alerts'))}</td><td class='num'>{n(w.get('investigations'))}</td>"
                     f"<td class='num'>{pct(w.get('sop_followed'), w.get('investigations'))}</td>"
                     f"<td class='num'>{pct(w.get('fix_proposed'), w.get('investigations'))}</td></tr>")
        o.append("</table></div>")

    # Value
    o.append("<h2>Where the value comes from</h2><p class='sub'>Delivered = already happened. Available = Nudgebee has already found it; it needs a decision from your team to collect.</p>")
    o.append("<div class='card'><table><tr><th>Source</th><th></th><th class='num'>Hours</th><th class='num'>Value</th><th>Basis</th></tr>")
    for ln in v["lines"]:
        pill = "<span class='pill d'>delivered</span>" if ln["kind"] == "delivered" else "<span class='pill a'>available</span>"
        o.append(f"<tr><td class='q'>{E(ln['label'])}</td><td>{pill}</td><td class='num'>{ln['hours']:,.1f}</td>"
                 f"<td class='num'>{usd(ln['usd'])}</td><td class='def'>{E(ln['basis'])}</td></tr>")
    o.append(f"<tr><td class='q'>Delivered total</td><td></td><td class='num'><b>{v['delivered_hours']:,.1f}</b></td><td class='num'><b>{usd(v['delivered_usd'])}</b></td><td></td></tr>")
    o.append(f"<tr><td class='q'>Available on top</td><td></td><td class='num'><b>{v['available_hours']:,.1f}</b></td><td class='num'><b>{usd(v['available_usd'])}</b></td><td></td></tr></table>")
    a = v["assumptions"]
    roi = (f" — every $1 of it returned ≈ ${v['roi_multiple']:,.0f} of investigation and fix work (triage value not included)."
           if v.get("roi_multiple") else ".")
    o.append(f"<p class='small'>Engineer cost {usd(a['engineer_hourly_rate_usd'])}/hour."
             + (f" AI spend for these investigations: {usd(v['ai_cost_usd'])}{roi}" if v.get("ai_cost_usd") else "") + "</p></div>")

    # Funnel
    o.append("<h2>From alert flood to a short list</h2>")
    funnel = [("Alerts received", al.get("alerts"), ""),
              ("Distinct issues", al.get("unique_issues"), "after folding repeats"),
              ("Urgent issues (P0/P1)", al.get("urgent_issues"), "rated by Nudgebee")]
    if inc.get("opened") is not None:
        funnel.append(("Incidents opened", inc.get("opened"), "related alerts grouped"))
    pages = plat.get("page_decisions") or {}
    page_note = ""
    if pages:
        page_note = " Paging decisions: " + ", ".join(f"{n(c)} {E(k.replace('_', ' '))}" for k, c in sorted(pages.items(), key=lambda kv: -kv[1])) + "."
    o.append("<div class='card'>" + hbars(funnel) +
             f"<p class='small'>{n(al.get('duplicates'))} repeats folded, {n(al.get('suppressed'))} suppressed by rules, "
             f"{n(al.get('low_priority'))} rated low priority.{page_note}</p>")
    daily = m.get("daily") or []
    if daily:
        o.append("<h3 style='margin-top:14px'>Alerts per day</h3>" + daily_chart(daily, "alerts", "alerts"))
    o.append("</div>")

    # Around the clock
    if hourly.get("by_hour"):
        tot = num(hourly.get("office")) + num(hourly.get("night")) + num(hourly.get("weekend"))
        o.append("<h2>Around the clock</h2><div class='card'>"
                 f"<p><b>{pct(num(hourly.get('night')) + num(hourly.get('weekend')), tot)}</b> of investigations ran outside office hours: "
                 f"{n(hourly.get('night'))} on weekday evenings and nights, {n(hourly.get('weekend'))} at weekends — "
                 "each one an answer waiting for whoever picked up the alert.</p>" + hour_chart(hourly["by_hour"]) + "</div>")

    # By class
    by_class = m.get("by_class") or []
    if by_class:
        o.append("<h2>Where it works best</h2><div class='card'><table><tr><th>Alert type</th><th class='num'>Investigations</th>"
                 "<th class='num'>Root cause in</th><th class='num'>Followed an SOP</th><th class='num'>Came with a fix</th></tr>")
        for c in by_class[:10]:
            o.append(f"<tr><td>{E(c.get('class') or 'other')}</td><td class='num'>{n(c.get('investigations'))}</td>"
                     f"<td class='num'>{dur(c.get('rc_median_s'))}</td><td class='num'>{pct(c.get('sop_followed'), c.get('investigations'))}</td>"
                     f"<td class='num'>{pct(c.get('fix_proposed'), c.get('investigations'))}</td></tr>")
        o.append("</table><p class='small'>Alert types with a low SOP share are where a runbook in the knowledge base would help most.</p></div>")

    # Services
    if svc.get("top"):
        o.append(f"<h2>Where the alerts come from</h2><div class='card'><p>{n(svc.get('services'))} services and workloads raised alerts; "
                 f"the 10 below produced <b>{n(svc.get('top10_share'))}%</b> of them.</p>"
                 "<table><tr><th>Service / workload</th><th class='num'>Alerts</th><th class='num'>Distinct issues</th><th class='num'>Investigated</th></tr>")
        for s in svc["top"]:
            o.append(f"<tr><td>{E(s.get('service') or '')}</td><td class='num'>{n(s.get('alerts'))}</td>"
                     f"<td class='num'>{n(s.get('issues'))}</td><td class='num'>{n(s.get('investigated'))}</td></tr>")
        o.append("</table></div>")

    # Team & AI, evidence
    if eng or plat or q.get("checks_by_source"):
        o.append("<h2>Your team and Nudgebee</h2><div class='tiles'>")
        if eng:
            o.append(tile("People using it", n(eng.get("people")), "asked questions or ran automations"))
            o.append(tile("Requests from people", n(eng.get("asked_by_people")), "beyond the automatic investigations"))
            o.append(tile("Background AI work", n(eng.get("background")), "triage, incident analysis, follow-ups"))
        if plat.get("graph_nodes"):
            o.append(tile("Service map", n(plat.get("graph_nodes")), f"components and {n(plat.get('graph_edges'))} dependencies it reasons over"))
        o.append("</div><div class='two'>")
        if eng.get("by_source"):
            o.append("<div class='card'><h3>What the AI did besides investigating</h3>"
                     + hbars([(ai_label(r.get("source")), r.get("runs"), (f"{n(r['people'])} people" if r.get("people") else "")) for r in eng["by_source"][:7]])
                     + "</div>")
        if q.get("checks_by_source"):
            cbs = sorted(q["checks_by_source"].items(), key=lambda kv: -kv[1])
            o.append(f"<div class='card'><h3>Evidence it gathered — {n(q.get('checks_total'))} checks</h3>"
                     + hbars([(k.capitalize(), c, "") for k, c in cbs]) + "</div>")
        o.append("</div>")

    # Noise
    if noise.get("rules_scored") or al.get("short_self_resolved"):
        o.append("<h2>Noise you can switch off</h2><div class='card'>")
        if noise.get("rules_scored"):
            tr = num(noise.get("tunable_rules"))
            o.append(f"<p>Nudgebee scored {n(noise.get('rules_scored'))} alert rules from their firing history. "
                     f"{n(tr)} {'has' if tr == 1 else 'have'} a suggested threshold that would have avoided about "
                     f"<b>{n(noise.get('avoidable_firings'))}</b> of {n(noise.get('tunable_firings'))} firings in this period.</p>")
        o.append(f"<p>{n(al.get('short_self_resolved'))} alerts cleared themselves within 5 minutes with nobody acting.</p>")
        top = noise.get("top_tunable") or []
        if top:
            o.append("<table><tr><th>Alert rule</th><th class='num'>Firings</th><th class='num'>Threshold now → suggested</th><th class='num'>Fewer firings</th></tr>")
            for r in top[:8]:
                o.append(f"<tr><td>{E(r.get('alert_name') or r.get('metric_name') or '—')}</td><td class='num'>{n(r.get('firings_in_window'))}</td>"
                         f"<td class='num'>{E(str(r.get('current_threshold')))} → {E(str(r.get('suggested_threshold')))}</td>"
                         f"<td class='num'>{n(r.get('estimated_reduction'))}%</td></tr>")
            o.append("</table>")
        o.append("</div>")

    # Recurring
    top_rec = rec.get("top") or []
    if top_rec:
        o.append(f"<h2>Problems that keep coming back</h2><div class='card'><p>{n(rec.get('issues_recurring'))} issues fired more than once, "
                 f"producing {n(rec.get('firings_from_recurring'))} alerts. Fixing the top few removes most of the load.</p>"
                 "<table><tr><th>Issue</th><th class='num'>Firings</th><th>First seen</th><th>Root cause</th></tr>")
        for r in top_rec[:10]:
            o.append(f"<tr><td>{E((r.get('title') or '')[:110])}<div class='def'>{E(r.get('class') or '')}</div></td>"
                     f"<td class='num'>{n(r.get('firings'))}</td><td>{E(r.get('first_seen') or '—')}</td>"
                     f"<td>{'explained' if r.get('explained') else '<span class=muted>not yet</span>'}</td></tr>")
        o.append("</table></div>")

    if nv.get("highlights"):
        o.append("<h2>What it looked like in practice</h2><div class='card'>")
        for h in nv["highlights"]:
            o.append(f"<div class='example'><h3>{E(h.get('title', ''))}</h3><div class='meta'>{E(h.get('meta', ''))}</div>"
                     f"<p>{E(h.get('body', ''))}</p></div>")
        o.append("</div>")

    if sp.get("act_gap_median_s"):
        o.append("<h2>The next step: act on what Nudgebee already knows</h2><div class='card'>"
                 f"<p>Today the root cause is ready <b>{dur(sp.get('rc_median_s'))}</b> after an alert arrives, and the alert then stays open a further "
                 f"<b>{dur(sp.get('act_gap_median_s'))}</b> (typical) before it clears. Some alerts clear on their own; the rest of that time is people "
                 f"applying a fix. {n(ps.get('with_command'))} of the proposed actions already carry the exact command, a verification step and a "
                 "rollback, ready to run from the alert behind an approval.</p></div>")

    if nv.get("recommendations"):
        o.append("<h2>Recommendations</h2><div class='card'>")
        for i, r in enumerate(nv["recommendations"], 1):
            o.append(f"<div class='reco'><div class='i'>{i}</div><div><h3>{E(r.get('title', ''))}</h3><div>{E(r.get('body', ''))}</div>"
                     + (f"<div class='small'>{E(r['value'])}</div>" if r.get("value") else "") + "</div></div>")
        o.append("</div>")

    # Method and definitions
    o.append("<h2>How these numbers were produced</h2><div class='card small'><ul>")
    o.append("<li>Read directly from your Nudgebee database for the period above. Counts and times are measured; only the engineer minutes per task, listed in the value table, are assumptions.</li>")
    o.append("<li>“Typical” is the median: half were faster. Averages are pulled up by a few long cases"
             + (f" (average time to analyse: {dur(inv.get('investigate_mean_s'))}; average pick-up: {dur(sp.get('pickup_mean_s'))})" if inv.get("investigate_mean_s") else "") + ".</li>")
    o.append(f"<li>Investigation starts: alert received → automatic investigation started ({n(sp.get('pickup_measured'))} alerts). "
             f"SOP found: investigation start → first runbook retrieved from your knowledge base ({n(sop.get('find_measured'))} investigations). "
             "Followed: the agent opened the runbook and worked from it. "
             f"Root cause ready: alert received → root-cause analysis finished ({n(sp.get('rc_measured'))} alerts). "
             f"Alert cleared: root cause ready → the monitoring tool cleared the alert ({n(sp.get('act_gap_measured'))} alerts).</li>")
    o.append("<li>Issues explained counts distinct problems, not alerts: an alert that fires 50 times is one issue. Fix plans count investigations whose alert has a remediation plan with at least one action.</li>")
    o.append(f"<li>Assumptions: {E(', '.join(f'{k.replace(chr(95), chr(32))} = {val}' for k, val in a.items() if k != 'annualize'))}.</li>")
    o.append("<li>Investigation and agent durations are capped at one hour each, so one stuck run cannot inflate the totals.</li>")
    for c in nv.get("caveats") or []:
        o.append(f"<li>{E(c)}</li>")
    if (m.get("_fallbacks") or {}).get("speed"):
        o.append("<li>This installation's version does not record when an investigation run started, so pick-up and "
                 "root-cause times are measured from when the run was queued, and re-runs are not separated from automatic runs. "
                 "Treat them as approximate.</li>")
    if m.get("_errors"):
        o.append(f"<li>Not available on this installation's version: {E(', '.join(m['_errors']))}.</li>")
    o.append("</ul></div><footer>Prepared with Nudgebee.</footer></div></body></html>")
    return "".join(o)


def cmd_render(args):
    metrics = json.load(open(args.metrics))
    value = json.load(open(args.value))
    narrative = json.load(open(args.narrative)) if args.narrative else {}
    with open(args.out, "w") as fh:
        fh.write(render(metrics, value, narrative))
    print(f"wrote {args.out}")


# ---------------------------------------------------------------- pdf

BROWSERS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


def find_browser():
    import shutil
    for b in ([os.environ["NB_CHROME"]] if os.environ.get("NB_CHROME") else []) + BROWSERS:
        path = b if os.path.isabs(b) else shutil.which(b)
        if path and os.path.exists(path):
            return path
    return None


def cmd_pdf(args):
    import tempfile
    browser = find_browser()
    if not browser:
        sys.exit("pdf: no Chrome, Chromium, Edge or Brave found (set NB_CHROME to its path), "
                 "or open the HTML in a browser and use File > Print > Save as PDF")
    src = os.path.abspath(args.html)
    out = os.path.abspath(args.out)
    with tempfile.TemporaryDirectory() as profile:  # a throwaway profile: never the user's own
        proc = subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                               f"--user-data-dir={profile}", "--no-pdf-header-footer", f"--print-to-pdf={out}",
                               "file://" + src], capture_output=True, text=True, timeout=180)
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        sys.exit(f"pdf: the browser did not write {out}: {(proc.stderr or '').strip()[-300:]}")
    os.chmod(out, 0o600)
    print(f"wrote {out}")


def main():
    os.umask(0o077)  # metrics.json, value.json and the report hold the customer's data: readable only by the user
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tenants")
    c = sub.add_parser("collect")
    c.add_argument("--tenant", required=True)
    c.add_argument("--accounts", help="comma-separated account ids; default: every account of the tenant")
    c.add_argument("--from", dest="date_from", required=True)
    c.add_argument("--to", dest="date_to", required=True, help="exclusive")
    c.add_argument("--tz", default="UTC", help="IANA zone for office hours and daily buckets")
    c.add_argument("--examples", action="store_true",
                   help="also collect a few RCA texts for highlights (off by default: they are raw incident text)")
    c.add_argument("--out", default="metrics.json")
    vv = sub.add_parser("value")
    vv.add_argument("metrics")
    vv.add_argument("--assumptions")
    vv.add_argument("--out", default="value.json")
    r = sub.add_parser("render")
    r.add_argument("metrics")
    r.add_argument("value")
    r.add_argument("--narrative")
    r.add_argument("--out", default="report.html")
    pd = sub.add_parser("pdf")
    pd.add_argument("html")
    pd.add_argument("--out", default="report.pdf")
    args = p.parse_args()
    {"tenants": cmd_tenants, "collect": cmd_collect, "value": cmd_value, "render": cmd_render, "pdf": cmd_pdf}[args.cmd](args)


if __name__ == "__main__":
    main()
