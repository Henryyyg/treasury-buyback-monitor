"""Treasury buyback data, calculations and headline formatting."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import json
import re
import time
import xml.etree.ElementTree as ET

import pandas as pd

API = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/"
SOURCE = "https://fiscaldata.treasury.gov/datasets/treasury-securities-buybacks/"
RELEASES = "https://www.treasurydirect.gov/auctions/announcements-data-results/buy-backs/"
SCHEDULE_XML = "https://home.treasury.gov/system/files/221/Tentative-Buyback-Schedule.xml"
SCHEDULE_PDF = SCHEDULE_XML.replace(".xml", ".pdf")
GROUP = ["operation_type", "security_type", "maturity_bucket"]
AMOUNTS = ["max_par_amt_redeemed", "total_par_amt_offered", "total_par_amt_accepted"]
COUNTS = ["nbr_issues_accepted", "nbr_issues_eligible"]
METRICS = {
    "max_par_amt_redeemed": ("Maximum purchase", "money"),
    "total_par_amt_offered": ("Offered", "money"),
    "total_par_amt_accepted": ("Accepted", "money"),
    "unused": ("Unused capacity", "money"),
    "offer_cover": ("Offer-to-cover", "ratio"),
    "offer_capacity": ("Offer-to-capacity", "ratio"),
    "utilisation": ("Capacity utilisation", "percent"),
    "acceptance_rate": ("Offer acceptance rate", "percent"),
    "nbr_issues_accepted": ("Issues accepted", "count"),
    "nbr_issues_eligible": ("Issues eligible", "count"),
    "issue_rate": ("Issue acceptance rate", "percent"),
}

def fetch_url(url, timeout=25):
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": "TreasuryBuybackMonitor/1.0"}), timeout=timeout) as res:
                return res.read()
        except (OSError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)

def fetch_table(endpoint):
    rows, page = [], 1
    while True:
        params = {
            "filter": "operation_date:gte:2024-01-01",
            "sort": "-operation_date",
            "page[size]": 10000,
            "page[number]": page,
        }
        payload = json.loads(fetch_url(API + endpoint + "?" + urlencode(params)))
        batch = payload["data"]
        rows.extend(batch)
        total = int(payload["meta"]["total-pages"])
        if page >= total:
            break
        if not batch:
            raise ValueError("Unexpected empty page in Treasury API")
        page += 1
    return rows

def cleaned(frame):
    return frame.replace({"null": None, "": None, "N/A": None})

def clock(value):
    if pd.isna(value):
        return ""
    for template in ("%I:%M %p", "%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(str(value).strip(), template).strftime("%H:%M")
        except ValueError:
            pass
    return str(value).strip()

def normalise_type(value):
    return str(value).strip().title()

def normalise_security(value):
    return "TIPS" if str(value).strip().upper() == "TIPS" else str(value).strip().title()

def normalise_bucket(value):
    return re.sub(r"\s+", " ", str(value).strip()).upper()

def prepare_operations(rows):
    f = cleaned(pd.DataFrame(rows))
    required = GROUP + AMOUNTS + COUNTS + ["operation_date", "operation_start_time_est"]
    missing = set(required) - set(f.columns)
    if missing:
        raise ValueError("Treasury operation fields missing: " + ", ".join(sorted(missing)))
    f["operation_date"] = pd.to_datetime(f["operation_date"], errors="raise")
    for field in AMOUNTS + COUNTS:
        f[field] = pd.to_numeric(f[field], errors="coerce")
    f["start"] = f["operation_start_time_est"].map(clock)
    f["operation_type"] = f["operation_type"].map(normalise_type)
    f["security_type"] = f["security_type"].map(normalise_security)
    f["maturity_bucket"] = f["maturity_bucket"].map(normalise_bucket)
    f["id"] = f["operation_date"].dt.strftime("%Y-%m-%d") + "|" + f["start"]
    if f["id"].duplicated().any():
        raise ValueError("Duplicate Treasury operation date/start keys; refusing ambiguous results")
    f["complete"] = f[AMOUNTS + COUNTS].notna().all(axis=1)
    max_amt, offered, accepted = (f[k] for k in AMOUNTS)
    def div(a,b):
        return a.div(b.where(b > 0))
    f["unused"] = (max_amt - accepted).clip(lower=0)
    f["offer_cover"] = div(offered, accepted)
    f["offer_capacity"] = div(offered, max_amt)
    f["utilisation"] = 100 * div(accepted, max_amt)
    f["acceptance_rate"] = 100 * div(accepted, offered)
    f["issue_rate"] = 100 * div(f["nbr_issues_accepted"], f["nbr_issues_eligible"])
    f["status"] = "Pending / no result"
    f.loc[f["complete"] & (accepted == max_amt), "status"] = "Full purchase"
    f.loc[f["complete"] & (accepted < max_amt) & (offered >= max_amt), "status"] = "Below maximum"
    f.loc[f["complete"] & (accepted < max_amt) & (offered < max_amt), "status"] = "Insufficient offers"
    f.loc[f["complete"] & ((accepted > max_amt) | (accepted > offered)), "status"] = "Check source"
    f.loc[~f["complete"] & f.get("special_ann_pdf", pd.Series(None, index=f.index)).notna(), "status"] = "Special announcement / no result"
    return f.sort_values(["operation_date","start"], ascending=False).reset_index(drop=True)

def prepare_details(rows):
    f = cleaned(pd.DataFrame(rows))
    f["operation_date"] = pd.to_datetime(f["operation_date"], errors="raise")
    f["maturity_date"] = pd.to_datetime(f["maturity_date"], errors="coerce")
    f["id"] = f["operation_date"].dt.strftime("%Y-%m-%d") + "|" + f["operation_start_time_est"].map(clock)
    for k in ("coupon_rate_pct", "par_amt_accepted", "weighted_avg_accepted_price"):
        f[k] = pd.to_numeric(f[k], errors="coerce")
    f["years_remaining"] = (f["maturity_date"] - f["operation_date"]).dt.days / 365.2425
    if f.duplicated(["id","cusip_nbr"]).any():
        raise ValueError("Duplicate security records; refusing double-counting")
    return f

def parse_schedule(data):
    root = ET.fromstring(data)
    for e in root.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    rows = []
    for entry in root.findall(".//BuybackCalendarDate"):
        get = entry.findtext
        security = normalise_security(get("SecurityType"))
        bucket = re.sub(r"^(?:Nominal Coupons|TIPS)\s+", "", get("PurchaseBucketName", ""), flags=re.I)
        rows.append({
            "operation_date": get("OperationDate"), "announcement_date": get("AnnouncementDate"),
            "settlement_date": get("SettlementDate"), "start": clock(get("OperationStartTimeEasternUS")),
            "close": clock(get("OperationEndTimeEasternUS")), "operation_type": normalise_type(get("OperationType")),
            "security_type": security, "maturity_bucket": normalise_bucket(bucket),
            "min": get("MinimumPurchaseAmountDollars"), "max": get("MaximumPurchaseAmountDollars"),
        })
    if not rows:
        raise ValueError("No operations parsed from tentative buyback schedule")
    f = pd.DataFrame(rows)
    for k in ["min","max"]:
        f[k] = pd.to_numeric(f[k], errors="raise")
    f["operation_date"] = pd.to_datetime(f["operation_date"], errors="raise")
    f["id"] = f["operation_date"].dt.strftime("%Y-%m-%d") + "|" + f["start"]
    return root.findtext("BuybackCalendarName"), pd.Timestamp(root.findtext("StartDate")), pd.Timestamp(root.findtext("EndDate")), f.sort_values(["operation_date","start"])

def matched_schedule(schedule, ops):
    # Match time, purpose, security and bucket; do not assign results to a changed schedule.
    keys = ["id"] + GROUP
    joined = schedule.merge(ops[keys + ["complete", "total_par_amt_accepted", "max_par_amt_redeemed", "status"]], on=keys, how="left", validate="one_to_one")
    today = pd.Timestamp(datetime.now(ZoneInfo("America/New_York")).date())
    matched = joined["complete"].eq(True)
    joined["schedule_status"] = "Tentative"
    joined.loc[joined["operation_date"] < today, "schedule_status"] = "Past date / result not matched"
    joined.loc[joined["operation_date"] == today, "schedule_status"] = "Today / awaiting result"
    joined.loc[joined["status"].notna(), "schedule_status"] = joined["status"]
    joined.loc[matched, "schedule_status"] = joined.loc[matched, "status"]
    return joined

def bucket_label(value):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(Y|MO) TO (\d+(?:\.\d+)?)(Y|MO)", str(value).upper())
    if not m:
        return str(value)
    a, au, b, bu = m.groups()
    if au == bu == "Y":
        return f"{a}-{b}-year"
    unit = {"Y":"year", "MO":"month"}
    return f"{a}-{unit[au]} to {b}-{unit[bu]}"

def tenor_label(security, bucket):
    label = bucket_label(bucket)
    return label if security == "Nominal Coupons" else f"{security} {label}"

def tenor_sort_key(pair):
    security, bucket = pair
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(Y|MO) TO (\d+(?:\.\d+)?)(Y|MO)", str(bucket).upper())
    if match:
        a, au, z, zu = match.groups()
        bounds = (float(a) / (12 if au == "MO" else 1),
                  float(z) / (12 if zu == "MO" else 1))
    else:
        bounds = (float("inf"), float("inf"))
    return (security != "Nominal Coupons", security, *bounds, bucket)

def tenor_groups(ops):
    """Stable curve order, nominal coupons before TIPS."""
    pairs = ops[["security_type", "maturity_bucket"]].drop_duplicates()
    return sorted(pairs.itertuples(index=False, name=None), key=tenor_sort_key)

def latest_by_tenor(ops):
    """Latest completed result per purpose, security and maturity bucket, newest first."""
    completed = ops.loc[ops.complete].sort_values(
        ["operation_date", "start"], ascending=False
    )
    return completed.drop_duplicates(GROUP).reset_index(drop=True)

def filter_operation_dates(ops, start=None, end=None):
    """Apply inclusive calendar-date bounds without altering other columns."""
    dates = ops["operation_date"].dt.normalize()
    mask = pd.Series(True, index=ops.index)
    if start is not None:
        mask &= dates.ge(pd.Timestamp(start).normalize())
    if end is not None:
        mask &= dates.le(pd.Timestamp(end).normalize())
    return ops.loc[mask].sort_values(["operation_date", "start"], ascending=False)

def date_bounds(period, today):
    """Preset windows include the current date and use calendar days."""
    today = pd.Timestamp(today).normalize()
    if period == "All dates":
        return None, None
    if period == "Year to date":
        return today.replace(month=1, day=1), today
    days = {"Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90,
            "Last 6 months": None, "Last 12 months": None}
    if period in ("Last 6 months", "Last 12 months"):
        months = 6 if period == "Last 6 months" else 12
        return today - pd.DateOffset(months=months), today
    if period in days:
        return today - pd.Timedelta(days=days[period] - 1), today
    raise ValueError(f"Unknown date period: {period}")

def format_money(amount, decimals=3, usd=False):
    if pd.isna(amount):
        return "—"
    amount = Decimal(str(amount))
    multiplier, unit = (Decimal(1_000_000_000), "bln") if abs(amount) >= 1_000_000_000 else (Decimal(1_000_000),"mln")
    number = (amount / multiplier).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    s = format(number, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return ("USD " if usd else "") + s + unit

def headline(r, offer_decimals=1):
    if not r["complete"]:
        return None
    purpose = r["operation_type"].capitalize()
    bucket = bucket_label(r["maturity_bucket"])
    if r["security_type"] == "TIPS":
        bucket = "TIPS " + bucket
    maximum, offered, accepted = (r[k] for k in AMOUNTS)
    return (f"US Treasury Buyback [{purpose}, {bucket}, max {format_money(maximum, usd=True)}]: "
            f"Accepts {format_money(accepted, usd=True)} of {format_money(offered, offer_decimals)} offers, "
            f"accepts {int(r['nbr_issues_accepted'])} of {int(r['nbr_issues_eligible'])} eligible issues")

def prior_operations(ops, r):
    mask = ops["complete"] & ((ops["operation_date"] < r["operation_date"]) |
        ((ops["operation_date"] == r["operation_date"]) & (ops["start"] < r["start"])))
    for key in GROUP:
        mask &= ops[key].eq(r[key])
    return ops.loc[mask].sort_values(["operation_date","start"], ascending=False)

def comparison(ops, r):
    prior = prior_operations(ops, r)
    out = []
    for k, (name, kind) in METRICS.items():
        hist = prior[k].dropna()
        latest = r[k]
        percentile = (100 * ((hist < latest).sum() + 0.5 * (hist == latest).sum()) / len(hist)) if len(hist) and pd.notna(latest) else None
        sd = hist.std(ddof=0) if len(hist) else 0
        zscore = (latest-hist.mean())/sd if len(hist)>=6 and sd>0 and pd.notna(latest) else None
        qlo,qhi = hist.quantile([.1,.9]) if len(hist)>=6 else (None,None)
        flag = ""
        if len(hist)>=6 and pd.notna(latest):
            # Strict inequalities keep repeated purchases at the cap from becoming outliers.
            if latest > qhi: flag = "High"
            elif latest < qlo: flag = "Low"
        out.append({"field":k, "Metric":name, "kind":kind, "Latest":latest,
                    "Previous":prior.iloc[0][k] if len(prior) else None,
                    "6-op avg":prior.head(6)[k].mean(), "6-op n":int(prior.head(6)[k].count()),
                    "Percentile":percentile, "Z-score":zscore, "History n":len(hist), "Flag":flag})
    return pd.DataFrame(out)

def format_metric(value, kind):
    if pd.isna(value): return "—"
    if kind == "money": return format_money(value)
    if kind == "ratio": return f"{value:.2f}x"
    if kind == "percent": return f"{value:.2f}%"
    return f"{value:.1f}".rstrip("0").rstrip(".")

def release_url(r, field="results_pdf"):
    file = r.get(field)
    if not isinstance(file,str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", file):
        return None
    return f"https://www.treasurydirect.gov/instit/annceresult/press/preanre/{r['operation_date'].year}/{file}"
