# OMG Key Event Dashboard — Streamlit

Streamlit port of the OMG Cowork artifact dashboard. Same data model, same campaign-ID lookup, same 15% agency markup, same Indiana/Illinois region filter. Deployable to Streamlit Community Cloud in about 5 minutes.

## What's in this repo

| File | Purpose |
|---|---|
| `app.py` | The Streamlit app. Single-file, no extra modules. |
| `dealers.json` | The 20-dealer config — workspace names, GA4 IDs, per-category campaign-ID lookups, fallback values. Keep this in sync with the Cowork artifact's DEALERS array when you change one or the other. |
| `requirements.txt` | Python dependencies (Streamlit + pandas, that's it). |
| `.streamlit/config.toml` | OMG brand colors as Streamlit theme. |

## Run locally

```bash
git clone <this repo>
cd omg-dashboard-streamlit
pip install -r requirements.txt
streamlit run app.py
```

Then open the URL Streamlit prints (usually `http://localhost:8501`).

## Deploy to Streamlit Community Cloud (free)

1. Push this repo to GitHub (public OR private — private requires the GitHub integration).
2. Go to https://share.streamlit.io and sign in with GitHub.
3. Click **New app**, select your repo, branch `main`, main file `app.py`.
4. Click **Deploy**. Takes about 60 seconds.
5. You'll get a `*.streamlit.app` URL you can share with the team.

To restrict who can view it, set the app to **Private** in Streamlit Cloud settings (Premium-tier feature) or put it behind a Cloudflare Access policy / your existing SSO.

## Loading data

The app reads cache JSON in the same format the Cowork dashboard's scheduled tasks produce (`omg_dashboard_cache.json`). Two ways to load:

### Option A — Upload each time (works out of the box)

1. Download `omg_dashboard_cache.json` from your Google Drive (the most-recent revision).
2. In the deployed app's sidebar, choose **Upload cache JSON** and pick the file.
3. The dashboard re-renders with live numbers.

This works immediately with zero setup. The downside is it's manual.

### Option B — Auto-pull from Google Drive (one-time setup)

To have the app fetch the cache itself, you need a Google Cloud service account with Drive read access:

1. In Google Cloud Console, create a **Service Account** and download its JSON key.
2. In Google Drive, share `omg_dashboard_cache.json` with that service account's email (Viewer permission is fine).
3. In Streamlit Cloud → app settings → **Secrets**, paste the contents of the JSON key under a `gcp_service_account` heading (TOML format).
4. Modify `app.py` — there's a placeholder section where the Drive client would plug in. Use `google-api-python-client` to call Drive's `files.list` + `files.get_media`, decode the bytes, and pass into the existing flow.

Happy to extend this for you if you want full live-pull functionality — just ask.

## How attribution + math works

(Same as the Cowork dashboard — captured here for reference.)

For each dealer and each of the six categories (`psNew`, `psUsed`, `vlaNew`, `vlaUsed`, `metaNew`, `metaUsed`):

- **Events** = sum of GA4 Conversions where the row's `First user campaign ID` is in the dealer's category-specific campaign-ID list.
- **Spend** = sum of Google Ads `$ Cost` (for PS/VLA) or Meta `Spend` (for Meta categories) where the row's `Campaign ID` matches the same list. Meta also has a name-based fallback: campaigns with "New"/"Used" in their name that aren't otherwise mapped get bucketed by name.
- **15% markup** applied to all Google Ads + Meta spend at render time.
- **CPA** = spend / events (only when events > 0).

When no cache is loaded, each dealer falls back to a baseline tuple stored in `dealers.json` under `cached`, prorated to the picked date range.

## Caveats worth knowing

- GA4 attribution is first-touch. Meta is structurally undercounted by 30–50% due to iOS ATT and Safari ITP blocking click-through tracking. The true CPA for Meta is meaningfully better than the dashboard shows.
- Spend values in cache come from Adzviser's reported actuals × 1.15. They typically run 6–20% under whatever budget the team has written in their planning sheet.
- "Last 30 days" and "Custom" date ranges currently use the baseline + proration path, not live data. To support those properly, you'd need a per-day cache rather than a per-month one — meaningful change to the upstream scheduled task.

## When to update `dealers.json`

Any time campaign IDs change in the team's Key Event Report sheet (new campaigns launched, old ones retired), this file needs to be kept in sync. If you're maintaining both the Cowork artifact and this Streamlit app, treat the artifact's DEALERS array as source of truth and re-extract `dealers.json` from it.

There's a small Python helper in the original Cowork outputs (`variance_analysis.py`'s `parse_dashboard_lookup` function) that pulls the array out of `dashboard.html`. Keep both in sync or migrate fully to one or the other.
