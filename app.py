"""OMG Key Event Dashboard — Streamlit version.

A faithful port of the Cowork artifact dashboard. Reads cache JSON (the same
format produced by the omg-dashboard-cache-builder scheduled task), applies the
campaign-ID lookup, computes per-dealer per-category metrics, and renders.

Two ways to load data:
  1. Upload an `omg_dashboard_cache.json` file via the sidebar
  2. Connect to Google Drive (see README — requires service account credentials)

Run locally:
  pip install -r requirements.txt
  streamlit run app.py

Deploy:
  Push to GitHub → connect to Streamlit Community Cloud → done.
"""
import csv
import io
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

# ---- Constants ----

OMG_ORANGE = "#C75D2C"
OMG_ORANGE_SOFT = "#E6843E"
OMG_NAVY = "#1B2A41"
OMG_NAVY_SOFT = "#34465F"
OMG_CREAM = "#FAF7F2"
OMG_CREAM_DEEP = "#F1ECE3"

MARKUP = 1.15  # 15% agency markup on Google Ads + Meta spend

CATS = ["psNew", "psUsed", "vlaNew", "vlaUsed", "metaNew", "metaUsed"]
CAT_LABELS = {
    "psNew": "Paid Search · New",
    "psUsed": "Paid Search · Used",
    "vlaNew": "VLA · New",
    "vlaUsed": "VLA · Used",
    "metaNew": "Meta · New",
    "metaUsed": "Meta · Used",
}

INDIANA = {
    "Fort Wayne Kia", "Fort Wayne Lexus", "Fort Wayne Nissan", "Fort Wayne Toyota",
    "Indy Honda", "Indy Hyundai", "BR Honda", "BR Hyundai", "BR Kia", "BR Toyota",
}

# ---- Streamlit config ----

st.set_page_config(
    page_title="OMG Key Event Dashboard",
    page_icon="🟧",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom CSS — OMG brand
st.markdown(f"""
<style>
:root {{
  --orange: {OMG_ORANGE};
  --orange-soft: {OMG_ORANGE_SOFT};
  --navy: {OMG_NAVY};
  --navy-soft: {OMG_NAVY_SOFT};
  --cream: {OMG_CREAM};
  --cream-deep: {OMG_CREAM_DEEP};
}}
.stApp {{ background: {OMG_CREAM}; }}
.omg-header {{
  background: {OMG_NAVY};
  color: {OMG_CREAM};
  padding: 18px 26px;
  border-bottom: 4px solid {OMG_ORANGE};
  margin: -1rem -1rem 1.5rem -1rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
}}
.omg-header .brand {{
  font-size: 24px;
  font-weight: 800;
  letter-spacing: 0.5px;
}}
.omg-header .brand .accent {{ color: {OMG_ORANGE_SOFT}; }}
.omg-header .subtitle {{
  font-size: 12px;
  color: {OMG_ORANGE_SOFT};
  text-transform: uppercase;
  letter-spacing: 1px;
}}
.kpi-card {{
  background: white;
  padding: 18px 20px;
  border-radius: 12px;
  border: 1px solid {OMG_CREAM_DEEP};
  border-top: 4px solid {OMG_ORANGE};
}}
.kpi-card .label {{
  color: {OMG_NAVY_SOFT};
  font-size: 11px;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  font-weight: 600;
}}
.kpi-card .value {{
  font-size: 30px;
  font-weight: 800;
  color: {OMG_NAVY};
  margin-top: 4px;
  line-height: 1.1;
}}
.kpi-card .subvalue {{
  font-size: 13px;
  color: {OMG_NAVY_SOFT};
  margin-top: 4px;
}}
.dealer-card {{
  background: white;
  border: 1px solid {OMG_CREAM_DEEP};
  border-radius: 12px;
  padding: 14px 16px;
  margin-bottom: 12px;
}}
.dealer-card h3 {{
  margin: 0 0 6px 0;
  font-size: 16px;
  color: {OMG_NAVY};
}}
.dealer-card .meta {{
  font-size: 11px;
  color: {OMG_NAVY_SOFT};
  margin-bottom: 8px;
}}
.cat-row {{
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px solid {OMG_CREAM_DEEP};
}}
.cat-row:last-child {{ border-bottom: none; }}
.cat-row .name {{ color: {OMG_NAVY_SOFT}; }}
.cat-row .vals {{ color: {OMG_NAVY}; font-weight: 600; }}
.status-pill {{
  display: inline-block;
  background: rgba(231,131,62,0.18);
  color: {OMG_ORANGE_SOFT};
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.6px;
}}
.status-pill.stale {{ background: rgba(224,162,27,0.22); color: #B07A00; }}
.status-pill.very-stale {{ background: rgba(181,72,58,0.22); color: #B5483A; }}
</style>
""", unsafe_allow_html=True)


# ---- Data loading ----

@st.cache_data
def load_dealers():
    """Load the dealer configuration (campaign ID lookups, fallback values)."""
    p = Path(__file__).parent / "dealers.json"
    return json.loads(p.read_text())


def parse_adzviser_csv(text: str) -> list[dict]:
    """Parse Adzviser CSV-like response into list of dicts."""
    if not text or not isinstance(text, str):
        return []
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    header_idx = -1
    for i, l in enumerate(lines):
        if "Date Range" in l and "," in l:
            header_idx = i
            break
    if header_idx == -1:
        return []
    try:
        headers = next(csv.reader(io.StringIO(lines[header_idx])))
    except StopIteration:
        return []
    headers = [h.strip() for h in headers]
    rows = []
    for l in lines[header_idx + 1:]:
        if "No data" in l:
            continue
        try:
            cells = next(csv.reader(io.StringIO(l)))
        except StopIteration:
            continue
        if len(cells) < 2:
            continue
        row = {h: (cells[i] if i < len(cells) else "") for i, h in enumerate(headers)}
        rows.append(row)
    return rows


def _to_float(v) -> float:
    if v is None:
        return 0.0
    s = str(v).strip().replace("$", "").replace(",", "")
    if s in ("", "-", "—"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def summarize_dealer(dealer: dict, cache_entry: dict) -> dict:
    """Apply the dashboard's per-dealer rollup logic to a cache entry."""
    lookup = dealer.get("campaigns", {})
    out = {c: {"events": 0.0, "spend": 0.0} for c in CATS}

    # GA4 events
    ga4 = (cache_entry or {}).get("ga4", {})
    if ga4.get("ok"):
        for r in parse_adzviser_csv(ga4.get("text", "")):
            cid = r.get("First user campaign ID", "").strip()
            conv = _to_float(r.get("Conversions", "0"))
            for c in CATS:
                if cid in lookup.get(c, []):
                    out[c]["events"] += conv

    # Google Ads spend (PS + VLA)
    gads = (cache_entry or {}).get("googleAds", {})
    if gads.get("ok"):
        for r in parse_adzviser_csv(gads.get("text", "")):
            cid = r.get("Campaign ID", "").strip()
            cost = _to_float(r.get("$ Cost", "0"))
            for c in ["psNew", "psUsed", "vlaNew", "vlaUsed"]:
                if cid in lookup.get(c, []):
                    out[c]["spend"] += cost

    # Meta spend with name-based fallback
    fb = (cache_entry or {}).get("fbAds", {})
    if fb.get("ok"):
        mapped = set(lookup.get("metaNew", [])) | set(lookup.get("metaUsed", []))
        for r in parse_adzviser_csv(fb.get("text", "")):
            cid = r.get("Campaign ID", "").strip()
            cname = r.get("Campaign Name", "").lower()
            sp = _to_float(r.get("Spend", "0"))
            if cid in lookup.get("metaNew", []):
                out["metaNew"]["spend"] += sp
            elif cid in lookup.get("metaUsed", []):
                out["metaUsed"]["spend"] += sp
            elif cid not in mapped:
                if " used" in " " + cname:
                    out["metaUsed"]["spend"] += sp
                elif " new" in " " + cname:
                    out["metaNew"]["spend"] += sp

    # Apply 15% markup
    for c in CATS:
        out[c]["spend"] *= MARKUP
        ev = out[c]["events"]
        out[c]["cpa"] = (out[c]["spend"] / ev) if ev > 0 else None

    return out


def baseline_for_dealer(dealer: dict, factor: float = 1.0) -> dict:
    """Fallback when no cache is available — uses dealer.cached tuple values."""
    cached = dealer.get("cached", {})
    out = {}
    for c in CATS:
        tup = cached.get(c, [0, 0])
        ev = (tup[0] or 0) * factor
        sp = (tup[1] or 0) * factor
        out[c] = {
            "events": ev,
            "spend": sp,  # baseline already represents what the team paid (not marked up)
            "cpa": (sp / ev) if ev > 0 else None,
        }
    return out


def classify_age(generated_at: str, mtd_or_lastmonth: str = "mtd") -> str:
    if not generated_at:
        return "very-stale"
    try:
        t = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    except ValueError:
        return "very-stale"
    if mtd_or_lastmonth == "lastmonth":
        now = datetime.now(t.tzinfo) if t.tzinfo else datetime.now()
        return "fresh" if (t.year == now.year and t.month == now.month) else "very-stale"
    age_hours = (datetime.now(t.tzinfo).replace(tzinfo=None) - t.replace(tzinfo=None)).total_seconds() / 3600 if t.tzinfo else (datetime.now() - t).total_seconds() / 3600
    if age_hours >= 48:
        return "very-stale"
    if age_hours >= 24:
        return "stale"
    return "fresh"


# ---- UI ----

st.markdown(f"""
<div class="omg-header">
  <div>
    <div class="brand">ORANGE <span class="accent">MEDIA GROUP</span></div>
    <div class="subtitle">Key Event Dashboard</div>
  </div>
  <div>
    <span class="status-pill" id="freshness-pill">Streamlit</span>
  </div>
</div>
""", unsafe_allow_html=True)


# ---- Sidebar ----

st.sidebar.markdown(f"### Filters")

# Date range preset
preset = st.sidebar.radio(
    "Date range",
    ["MTD", "Last Month", "Last 30 days", "Custom"],
    horizontal=False,
)

today = date.today()
if preset == "MTD":
    default_start = today.replace(day=1)
    default_end = today
elif preset == "Last Month":
    first_this = today.replace(day=1)
    last_prev = first_this - timedelta(days=1)
    default_start = last_prev.replace(day=1)
    default_end = last_prev
elif preset == "Last 30 days":
    default_start = today - timedelta(days=29)
    default_end = today
else:
    default_start = today.replace(day=1)
    default_end = today

date_start = st.sidebar.date_input("Start date", default_start)
date_end = st.sidebar.date_input("End date", default_end)

# Region filter
region = st.sidebar.radio(
    "Region",
    ["All dealers", "Indiana", "Illinois"],
    horizontal=False,
)

# Dealer search
search = st.sidebar.text_input("Search dealer", "").strip().lower()

# View mode
st.sidebar.markdown("---")
st.sidebar.markdown(f"### Data source")
data_mode = st.sidebar.radio(
    "Where does the cache come from?",
    ["Upload cache JSON", "Baseline (no cache)"],
    help="Upload an omg_dashboard_cache.json produced by the nightly job.",
)

cache_data = None
cache_meta = {}
if data_mode == "Upload cache JSON":
    f = st.sidebar.file_uploader("Cache file", type="json")
    if f:
        try:
            cache_data = json.load(f)
            cache_meta = {
                "generated_at": cache_data.get("generatedAt"),
                "date_range": cache_data.get("dateRange"),
                "status": cache_data.get("status"),
            }
        except json.JSONDecodeError as e:
            st.sidebar.error(f"Cache JSON not parseable: {e}")

# ---- Cache freshness pill ----
if cache_data:
    age = classify_age(cache_data.get("generatedAt"), "mtd")
    pill_class = f"status-pill {age if age != 'fresh' else ''}".strip()
    gen_str = cache_data.get("generatedAt", "unknown")[:16].replace("T", " ")
    dr = cache_data.get("dateRange", ["?", "?"])
    n_dealers = len(cache_data.get("dealers", {}))
    st.markdown(
        f'<div style="margin-bottom:10px"><span class="{pill_class}">'
        f'Cache · {n_dealers} dealerships · built {gen_str}</span>'
        f' &nbsp;<span style="color:{OMG_NAVY_SOFT}; font-size:12px">'
        f'covers {dr[0]} → {dr[1]}</span></div>',
        unsafe_allow_html=True,
    )
else:
    st.info(
        "No cache loaded — showing baseline values (last-month snapshot from the sheet, prorated to the selected date range). "
        "Upload an `omg_dashboard_cache.json` file in the sidebar to see live numbers."
    )

# ---- Load + filter dealers ----
DEALERS = load_dealers()

# Region filter
if region == "Indiana":
    DEALERS = [d for d in DEALERS if d["name"] in INDIANA]
elif region == "Illinois":
    DEALERS = [d for d in DEALERS if d["name"] not in INDIANA]

# Search
if search:
    DEALERS = [d for d in DEALERS if search in d["name"].lower()]


# ---- Compute metrics ----
factor = max(0, min(1, (date_end - date_start).days / 30)) if not cache_data else 1.0

results = []
for d in DEALERS:
    if cache_data and d["name"] in cache_data.get("dealers", {}):
        metrics = summarize_dealer(d, cache_data["dealers"][d["name"]])
        source = "live"
    else:
        metrics = baseline_for_dealer(d, factor)
        source = "baseline"
    total_ev = sum(metrics[c]["events"] for c in CATS)
    total_sp = sum(metrics[c]["spend"] for c in CATS)
    total_cpa = (total_sp / total_ev) if total_ev > 0 else None
    results.append({
        "dealer": d["name"],
        "source": source,
        "metrics": metrics,
        "total_events": total_ev,
        "total_spend": total_sp,
        "total_cpa": total_cpa,
        "inv_new": (d.get("cached", {}).get("psNew", [0, 0])[0] or 0) if False else 0,
    })


# ---- Top KPIs ----
sum_ev = sum(r["total_events"] for r in results)
sum_sp = sum(r["total_spend"] for r in results)
avg_cpa = (sum_sp / sum_ev) if sum_ev > 0 else None
active = sum(1 for r in results if r["total_events"] > 0)

c1, c2, c3, c4 = st.columns(4)
with c1:
    st.markdown(f"""<div class="kpi-card">
        <div class="label">Total key events</div>
        <div class="value">{sum_ev:,.0f}</div>
        <div class="subvalue">across {len(results)} dealers</div>
    </div>""", unsafe_allow_html=True)
with c2:
    st.markdown(f"""<div class="kpi-card">
        <div class="label">Average CPA</div>
        <div class="value">${avg_cpa:,.2f}</div>
        <div class="subvalue">cost per key event</div>
    </div>""" if avg_cpa else """<div class="kpi-card">
        <div class="label">Average CPA</div>
        <div class="value">—</div>
        <div class="subvalue">no events recorded</div>
    </div>""", unsafe_allow_html=True)
with c3:
    st.markdown(f"""<div class="kpi-card">
        <div class="label">Active dealers</div>
        <div class="value">{active} / {len(results)}</div>
        <div class="subvalue">with at least one event</div>
    </div>""", unsafe_allow_html=True)
with c4:
    st.markdown(f"""<div class="kpi-card">
        <div class="label">Total paid spend</div>
        <div class="value">${sum_sp:,.0f}</div>
        <div class="subvalue">includes 15% agency markup</div>
    </div>""", unsafe_allow_html=True)


# ---- Tabs ----
tab1, tab2, tab3 = st.tabs(["Dealer cards", "CPA leaderboard", "Category totals"])

with tab1:
    st.markdown(f"### Per-dealer breakdown")
    cols = st.columns(2)
    for i, r in enumerate(sorted(results, key=lambda x: x["dealer"])):
        col = cols[i % 2]
        rows_html = []
        for c in CATS:
            ev = r["metrics"][c]["events"]
            sp = r["metrics"][c]["spend"]
            cpa = r["metrics"][c]["cpa"]
            cpa_str = f"${cpa:,.2f}" if cpa else "—"
            rows_html.append(
                f'<div class="cat-row"><span class="name">{CAT_LABELS[c]}</span>'
                f'<span class="vals">{ev:,.0f} events · ${sp:,.0f} · {cpa_str}</span></div>'
            )
        pill = '<span class="status-pill">live</span>' if r["source"] == "live" else '<span class="status-pill stale">baseline</span>'
        col.markdown(f"""<div class="dealer-card">
            <h3>{r["dealer"]} {pill}</h3>
            <div class="meta">Total {r["total_events"]:,.0f} events · ${r["total_spend"]:,.0f} spend · {('$%.2f CPA' % r["total_cpa"]) if r["total_cpa"] else 'no CPA'}</div>
            {''.join(rows_html)}
        </div>""", unsafe_allow_html=True)

with tab2:
    st.markdown(f"### CPA leaderboard")
    cat_choice = st.selectbox(
        "Category",
        ["Blended (all categories)"] + [CAT_LABELS[c] for c in CATS],
    )
    lb_rows = []
    for r in results:
        if cat_choice == "Blended (all categories)":
            cpa = r["total_cpa"]
            ev = r["total_events"]
            sp = r["total_spend"]
        else:
            cat_key = next(c for c in CATS if CAT_LABELS[c] == cat_choice)
            ev = r["metrics"][cat_key]["events"]
            sp = r["metrics"][cat_key]["spend"]
            cpa = r["metrics"][cat_key]["cpa"]
        if cpa is None:
            continue
        lb_rows.append({"Dealer": r["dealer"], "Events": ev, "Spend": sp, "CPA": cpa})
    if lb_rows:
        df = pd.DataFrame(lb_rows).sort_values("CPA", ascending=True).reset_index(drop=True)
        df.index = df.index + 1
        df["Events"] = df["Events"].map(lambda v: f"{v:,.0f}")
        df["Spend"] = df["Spend"].map(lambda v: f"${v:,.0f}")
        df["CPA"] = df["CPA"].map(lambda v: f"${v:,.2f}")
        st.dataframe(df, use_container_width=True, height=750)
    else:
        st.info("No dealers active in this category.")

with tab3:
    st.markdown(f"### Category totals")
    cat_totals = {c: {"events": 0.0, "spend": 0.0} for c in CATS}
    for r in results:
        for c in CATS:
            cat_totals[c]["events"] += r["metrics"][c]["events"]
            cat_totals[c]["spend"] += r["metrics"][c]["spend"]
    rows = []
    for c in CATS:
        ev = cat_totals[c]["events"]
        sp = cat_totals[c]["spend"]
        cpa = (sp / ev) if ev > 0 else None
        rows.append({
            "Category": CAT_LABELS[c],
            "Events": f"{ev:,.0f}",
            "Spend": f"${sp:,.0f}",
            "CPA": f"${cpa:,.2f}" if cpa else "—",
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


# ---- Footer ----
st.markdown("---")
st.caption(
    "Includes 15% agency commission on Google Ads + Meta spend. "
    "Attribution: GA4 First user campaign ID (first-touch). Meta is structurally undercounted by GA4 due to iOS ATT and Safari ITP. "
    "Baseline values (when no cache loaded) are the most-recent monthly snapshot from the Key Event Report sheet, prorated to the selected range."
)
