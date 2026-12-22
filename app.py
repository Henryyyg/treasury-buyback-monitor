"""US Treasury Buyback Monitor — Streamlit entry point."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import buybacks as b

st.set_page_config(page_title="US Treasury Buyback Monitor", layout="wide")
BLUE, ORANGE, GREY = "#408de8", "#f39a44", "#8292a6"
ET = ZoneInfo("America/New_York")
LONDON = ZoneInfo("Europe/London")

@st.cache_data(ttl=60, show_spinner=False)
def load_operations():
    return b.prepare_operations(b.fetch_table("buybacks_operations")), datetime.now(LONDON)

@st.cache_data(ttl=300, show_spinner=False)
def load_details():
    return b.prepare_details(b.fetch_table("buybacks_security_details"))

@st.cache_data(ttl=300, show_spinner=False)
def load_schedule():
    return b.parse_schedule(b.fetch_url(b.SCHEDULE_XML))

def get_data(loader, name, required=False):
    try:
        result = loader()
        st.session_state["last_" + name] = result
        return result
    except Exception as exc:
        if "last_" + name in st.session_state:
            st.warning(f"{name.title()} refresh failed. Showing the last successful retrieval; verify against Treasury before publishing. ({exc})")
            return st.session_state["last_" + name]
        st.warning(f"{name.title()} unavailable: {exc}")
        if required:
            st.stop()
        return None

def label(r):
    return f"{r['operation_date']:%d %b %Y} · {r['operation_type']} · {r['security_type']} · {b.bucket_label(r['maturity_bucket'])} ({r['start']} ET)"

def status_css(v):
    if v in ("Below maximum","Insufficient offers"):
        return "background-color: #f39a4430; color: #b9630d; font-weight: 700"
    if v == "Full purchase":
        return "color: #278455; font-weight: 600"
    if v == "Check source":
        return "color: #dc2626; font-weight: 700"
    return ""

def result_table(f, key, overview=False):
    if f.empty:
        st.info("No results for this selection.")
        return
    status_labels = {
        "Full purchase": "Full",
        "Below maximum": "Below max",
        "Insufficient offers": "Offers below max",
        "Pending / no result": "Pending",
        "Special announcement / no result": "No result",
        "Check source": "Check source",
    }
    view = pd.DataFrame({
        "Date": f.operation_date.dt.date.tolist(),
        "Tenor": [b.tenor_label(r.security_type, r.maturity_bucket) for _, r in f.iterrows()],
        "Max": (f.max_par_amt_redeemed / 1e9).tolist(),
        "Offered": (f.total_par_amt_offered / 1e9).tolist(),
        "Accepted": (f.total_par_amt_accepted / 1e9).tolist(),
        "Shortfall": (f.unused / 1e9).tolist(),
        "Util.": f.utilisation.tolist(),
        "Offer/cover": f.offer_cover.tolist(),
        "Issues": [f"{int(a)}/{int(e)}" if pd.notna(a) and pd.notna(e) else "—"
                   for a, e in zip(f.nbr_issues_accepted, f.nbr_issues_eligible)],
        "Status": f.status.map(lambda x: status_labels.get(x, x)).tolist(),
    })
    if not overview:
        view = view.drop(columns="Tenor")
    def flag_row(row):
        styles = [""] * len(row)
        if row["Status"] in ("Below max", "Offers below max"):
            for col in ["Accepted", "Shortfall", "Util.", "Status"]:
                styles[row.index.get_loc(col)] = status_css("Below maximum")
        elif row["Status"] == "Check source":
            styles[row.index.get_loc("Status")] = status_css("Check source")
        return styles
    formats = {c: "{:,.3f}" for c in ["Max", "Offered", "Accepted", "Shortfall"]}
    formats.update({"Util.": "{:.1f}%", "Offer/cover": "{:.2f}x"})
    config = {
        "Date": st.column_config.DateColumn("Date", format="DD MMM YYYY"),
        "Max": st.column_config.NumberColumn("Max", help="Maximum announced par amount, USD bln", format="%.3f"),
        "Offered": st.column_config.NumberColumn("Offered", help="Total par offered, USD bln", format="%.3f"),
        "Accepted": st.column_config.NumberColumn("Accepted", help="Total par accepted, USD bln", format="%.3f"),
        "Shortfall": st.column_config.NumberColumn("Shortfall", help="Maximum less accepted, USD bln", format="%.3f"),
        "Util.": st.column_config.NumberColumn("Util.", help="Accepted / maximum", format="%.1f%%"),
        "Offer/cover": st.column_config.NumberColumn("Offer/cover", help="Offered / accepted", format="%.2fx"),
        "Issues": st.column_config.TextColumn("Issues", help="Accepted / eligible issues"),
        "Status": st.column_config.TextColumn("Status", help="Orange: Treasury bought below its maximum"),
    }
    st.dataframe(
        view.style.apply(flag_row, axis=1).format(formats, na_rep="—"),
        hide_index=True, width="stretch", height=min(620, 36 * (len(view) + 1) + 4),
        column_config=config, key=f"{key}_results",
    )

def show_comparison(ops, row, key):
    comp = b.comparison(ops, row)
    n = len(b.prior_operations(ops, row))
    st.subheader("Comparable operation history")
    st.caption(f"Same operation type, security type and maturity bucket. {n} earlier completed operations; previous and six-operation average exclude selected operation.")
    show = comp.copy()
    for col in ["Latest","Previous","6-op avg"]:
        show[col] = [b.format_metric(x,k) for x,k in zip(comp[col], comp.kind)]
    show["Percentile"] = comp.Percentile.map(lambda v: f"{v:.1f}" if pd.notna(v) else "—")
    show["Z-score"] = comp["Z-score"].map(lambda v: f"{v:+.2f}" if pd.notna(v) else "—")
    cols = ["Metric","Latest","Previous","6-op avg","6-op n","Percentile","Z-score","History n","Flag"]
    def style_row(r):
        styles = [""] * len(r)
        flag = r["Flag"]
        if r["Metric"] in ("Accepted","Unused capacity","Capacity utilisation") and row.status in ("Below maximum","Insufficient offers"):
            flag = "Low"
        if flag in ("High","Low"):
            styles[r.index.get_loc("Latest")] = ("background-color: #408de826; color: #246abb; font-weight: 700" if flag == "High" else "background-color: #f39a4430; color: #b9630d; font-weight: 700")
        return styles
    st.dataframe(show[cols].style.apply(style_row,axis=1), hide_index=True, width="stretch")
    st.caption("Blue: above the prior 90th percentile. Orange: below the prior 10th percentile, or shortfall-related metrics when Treasury buys below its maximum. Historical flags require at least six valid observations and strict threshold crossings. Percentile uses midranks; Z-score uses prior population standard deviation.")

def show_charts(ops, row, key):
    prior = b.prior_operations(ops,row)
    hist = pd.concat([pd.DataFrame([row]),prior]).sort_values(["operation_date","start"])
    hist = hist.copy()
    hist["Date"] = hist.operation_date.dt.strftime("%Y-%m-%d") + " " + hist.start
    hist["Maximum"] = hist.max_par_amt_redeemed/1e9
    hist["Offered"] = hist.total_par_amt_offered/1e9
    hist["Accepted"] = hist.total_par_amt_accepted/1e9
    fig = go.Figure()
    for c, color in [("Offered",GREY),("Maximum",BLUE),("Accepted",ORANGE)]:
        fig.add_bar(x=hist.Date,y=hist[c],name=c,marker_color=color, hovertemplate="%{x}<br>%{y:.3f} USD bln<extra>"+c+"</extra>")
    fig.update_layout(barmode="group", title="Par amounts by operation",yaxis_title="USD bln",xaxis_title=None,legend_title=None)
    st.plotly_chart(fig,width="stretch",key=f"{key}_amount_chart")
    a,c = st.columns(2)
    with a:
        fig = go.Figure()
        fig.add_scatter(x=hist.Date,y=hist.utilisation,name="Capacity utilisation",mode="lines+markers",line=dict(color=BLUE))
        fig.add_hline(y=100,line_dash="dash",line_color=GREY)
        fig.update_layout(title="Capacity utilisation",yaxis_title="%",xaxis_title=None)
        st.plotly_chart(fig,width="stretch",key=f"{key}_util_chart")
    with c:
        fig=go.Figure()
        fig.add_scatter(x=hist.Date,y=hist.offer_cover,name="Offer-to-cover",mode="lines+markers",line=dict(color=BLUE))
        fig.add_scatter(x=hist.Date,y=hist.offer_capacity,name="Offer-to-capacity",mode="lines+markers",line=dict(color=ORANGE))
        fig.update_layout(title="Selling interest",yaxis_title="Ratio (x)",xaxis_title=None,legend_title=None)
        st.plotly_chart(fig,width="stretch",key=f"{key}_ratio_chart")
    full = hist.status.eq("Full purchase")
    streak = 0
    for s in hist.sort_values(["operation_date","start"],ascending=False).status:
        if s not in ("Below maximum","Insufficient offers"): break
        streak += 1
    m = st.columns(4)
    m[0].metric("Full-purchase frequency",f"{full.mean()*100:.1f}%",f"{full.sum()} of {len(hist)}",delta_color="off")
    m[1].metric("Average utilisation",b.format_metric(hist.utilisation.mean(),"percent"))
    m[2].metric("Cumulative unused",b.format_money(hist.unused.sum(),usd=True))
    m[3].metric("Consecutive shortfalls",str(streak))

def select_operation(f,key):
    choices = f[f.complete]
    if choices.empty:
        st.info("No completed results in this selection.")
        return None
    lookup = {r.id: label(r) for _,r in choices.iterrows()}
    selected = st.selectbox("Operation", list(lookup), format_func=lookup.get, key=f"{key}_op")
    return choices.loc[choices.id==selected].iloc[0]

def result_headline(r, precision):
    if r is None:
        return
    tenor = b.tenor_label(r.security_type, r.maturity_bucket)
    st.markdown(f"**Latest headline · {tenor} · {r.operation_date:%d %b %Y}**")
    if r.status == "Check source":
        st.warning("Check source values before publishing this headline.")
    st.code(b.headline(r, precision), language=None, wrap_lines=True)
    if r.status in ("Below maximum", "Insufficient offers"):
        st.caption(f"Below maximum by {b.format_money(r.unused, usd=True)} ({r.utilisation:.2f}% utilisation).")
    url = b.release_url(r)
    if url:
        st.caption(f"[Official result PDF]({url})")

def scope(ops, purpose, key, precision):
    f = ops[ops.operation_type.eq(purpose)].sort_values(
        ["operation_date", "start"], ascending=False
    )
    if f.empty:
        st.info("No results in this category.")
        return
    groups = b.tenor_groups(f)
    tenor_control, date_control = st.columns(2)
    selected = tenor_control.selectbox(
        "Tenor", [None, *groups], key=f"{key}_tenor",
        format_func=lambda group: "All tenors — latest results" if group is None else b.tenor_label(*group),
        placeholder="All tenors — latest results",
    )
    period = date_control.selectbox(
        "Date range",
        ["All dates", "Last 7 days", "Last 30 days", "Last 90 days",
         "Last 6 months", "Last 12 months", "Year to date", "Custom range"],
        key=f"{key}_date_period",
    )
    today = datetime.now(ET).date()
    if period == "Custom range":
        first = f.operation_date.min().date()
        last = max(today, f.operation_date.max().date())
        dates = st.date_input(
            "Custom date range", value=(first, last), min_value=first, max_value=last,
            format="DD/MM/YYYY", key=f"{key}_custom_range",
        )
        if not isinstance(dates, (tuple, list)) or len(dates) != 2:
            st.caption("Select a start and an end date.")
            return
        start_date, end_date = dates
    else:
        start_date, end_date = b.date_bounds(period, today)
    f = b.filter_operation_dates(f, start_date, end_date)
    latest = f[f.complete]
    st.caption("Newest first · USD bln · Orange = purchases below maximum · Issues = accepted / eligible")
    if selected is None:
        overview = b.latest_by_tenor(f)
        result_table(overview, key, overview=True)
        if not latest.empty:
            result_headline(latest.iloc[0], precision)
        return
    security, bucket = selected
    history = f[f.security_type.eq(security) & f.maturity_bucket.eq(bucket)]
    completed = history[history.complete]
    result_table(history, key)
    if not completed.empty:
        row = completed.iloc[0]
        result_headline(row, precision)
        with st.expander("Previous result, six-operation average & historical charts"):
            show_comparison(ops, row, key)
            if period != "All dates":
                st.caption("Prior-operation comparisons use all available earlier results; charts and downloadable history respect the date filter.")
            if st.checkbox("Show charts", key=f"{key}_show_charts"):
                show_charts(history, row, key)
            if st.checkbox("Historical headline & recap", key=f"{key}_historical_copy"):
                historic = select_operation(history, f"{key}_historic")
                if historic is not None:
                    st.code(b.headline(historic, precision), language=None, wrap_lines=True)
                    cv = b.comparison(ops, historic).set_index("field").loc["offer_cover"]
                    comparison = ""
                    if pd.notna(cv["Previous"]):
                        comparison = (f" (prev. {b.format_metric(cv['Previous'], 'ratio')}, "
                                      f"{int(cv['6-op n'])}-operation avg. {b.format_metric(cv['6-op avg'], 'ratio')})")
                    recap = (
                        f"BUYBACK: Treasury accepted {b.format_money(historic.total_par_amt_accepted, usd=True)} "
                        f"of {b.format_money(historic.total_par_amt_offered, usd=True)} offered in its "
                        f"{b.tenor_label(historic.security_type, historic.maturity_bucket)} "
                        f"{historic.operation_type.lower()} buyback (max. {b.format_money(historic.max_par_amt_redeemed, usd=True)}). "
                        f"Offer-to-cover was {b.format_metric(historic.offer_cover, 'ratio')}{comparison}, "
                        f"while utilisation was {historic.utilisation:.2f}%. Treasury accepted "
                        f"{int(historic.nbr_issues_accepted)} of {int(historic.nbr_issues_eligible)} eligible issues."
                    )
                    if historic.status in ("Below maximum", "Insufficient offers"):
                        recap += f" Purchases fell short of the maximum by {b.format_money(historic.unused, usd=True)}."
                    st.code(recap, language=None, wrap_lines=True)
                    url = b.release_url(historic)
                    if url:
                        st.caption(f"[Official result PDF]({url})")
    st.download_button("Download history CSV", history.to_csv(index=False).encode("utf-8"),
        f"{key}_history.csv", "text/csv", key=f"{key}_csv_history")

def cusips(ops):
    details = get_data(load_details,"CUSIP details")
    if details is None: return
    row=select_operation(ops,"cusip")
    if row is None: return
    cur=details[details.id.eq(row.id)].copy()
    if cur.empty:
        st.info("No security-level records published for this operation.")
        return
    actual=cur.par_amt_accepted.sum(min_count=1)
    accepted_count=int(cur.par_amt_accepted.gt(0).sum())
    if pd.isna(actual) or abs(actual-row.total_par_amt_accepted) > .01 or accepted_count != row.nbr_issues_accepted or len(cur)!=row.nbr_issues_eligible:
        st.warning("CUSIP detail records do not yet reconcile to all aggregate results. Check the Treasury release before using them.")
    else:
        st.success("Security-level accepted amount and issue counts reconcile to the aggregate result.")
    cur["Allocation (%)"]=cur.par_amt_accepted.div(row.total_par_amt_accepted if row.total_par_amt_accepted>0 else float("nan"))*100
    only=st.checkbox("Accepted securities only",value=False,key="cusip_only")
    if only: cur=cur[cur.par_amt_accepted.gt(0)]
    v=cur.sort_values("par_amt_accepted",ascending=False).rename(columns={"cusip_nbr":"CUSIP","coupon_rate_pct":"Coupon (%)","maturity_date":"Maturity","years_remaining":"Remaining years","weighted_avg_accepted_price":"Avg accepted price"})
    v["Accepted (USD mln)"]=v.par_amt_accepted/1e6
    st.dataframe(v[["CUSIP","Coupon (%)","Maturity","Remaining years","Accepted (USD mln)","Avg accepted price","Allocation (%)"]],hide_index=True,width="stretch",column_config={"Maturity":st.column_config.DateColumn(format="YYYY-MM-DD"),"Coupon (%)":st.column_config.NumberColumn(format="%.3f"),"Remaining years":st.column_config.NumberColumn(format="%.2f"),"Accepted (USD mln)":st.column_config.NumberColumn(format="%.3f"),"Avg accepted price":st.column_config.NumberColumn(format="%.3f"),"Allocation (%)":st.column_config.NumberColumn(format="%.2f")})
    st.download_button("Download operation CUSIPs CSV",cur.to_csv(index=False).encode(), "buyback_cusips.csv","text/csv",key="cusip_csv")
    st.subheader("Cumulative purchases by CUSIP — since 2024")
    purchased=details[details.par_amt_accepted.gt(0)&details.id.isin(ops.loc[ops.complete,"id"])]
    agg=purchased.groupby("cusip_nbr").agg(total=("par_amt_accepted","sum"),operations=("id","nunique"),coupon=("coupon_rate_pct","last"),maturity=("maturity_date","last")).reset_index()
    search=st.text_input("Search CUSIP",placeholder="e.g. 912810",key="cusip_search").strip().upper()
    if search: agg=agg[agg.cusip_nbr.str.contains(search,regex=False,na=False)]
    mode=st.radio("Rank by",["Total accepted","Purchase frequency"],horizontal=True,key="cusip_rank")
    agg=agg.sort_values("total" if mode=="Total accepted" else "operations",ascending=False)
    agg["Total (USD bln)"]=agg.total/1e9
    st.dataframe(agg.rename(columns={"cusip_nbr":"CUSIP","operations":"Operations purchased","coupon":"Coupon (%)","maturity":"Maturity"})[["CUSIP","Coupon (%)","Maturity","Total (USD bln)","Operations purchased"]],hide_index=True,width="stretch",column_config={"Maturity":st.column_config.DateColumn(format="YYYY-MM-DD"),"Total (USD bln)":st.column_config.NumberColumn(format="%.3f")})
    if len(agg):
        fig=px.bar(agg.head(15),x="cusip_nbr",y="Total (USD bln)" if mode=="Total accepted" else "operations",title="Top 15 securities",labels={"cusip_nbr":"CUSIP","operations":"Operations purchased"})
        st.plotly_chart(fig,width="stretch",key="cusip_chart")
    if search and not agg.empty:
        selected_cusip=st.selectbox("View security history",agg.cusip_nbr.tolist(),key="cusip_hist")
        h=details[details.cusip_nbr.eq(selected_cusip)].merge(ops[["id","operation_type","security_type","maturity_bucket"]],on="id",how="inner")
        st.dataframe(h[["operation_date","operation_type","maturity_bucket","par_amt_accepted","weighted_avg_accepted_price"]].sort_values("operation_date",ascending=False),hide_index=True,width="stretch")

def schedule_page(ops):
    st.markdown(f"[Official tentative calendar (PDF)]({b.SCHEDULE_PDF}) · [XML]({b.SCHEDULE_XML}) · [Announcements and results]({b.RELEASES})")
    data=get_data(load_schedule,"schedule")
    if data is None: return
    name,start,end,cal=data
    st.subheader(name)
    st.caption(f"Published calendar: {start:%d %b %Y} – {end:%d %b %Y}. Dates and tentative amounts may change.")
    joined=b.matched_schedule(cal,ops)
    today=pd.Timestamp(datetime.now(ET).date())
    next_ops=joined[(joined.operation_date>=today)&joined.schedule_status.isin(["Tentative","Today / awaiting result"])].sort_values(["operation_date","start"])
    if len(next_ops):
        r=next_ops.iloc[0]
        st.info(f"Next scheduled operation: {r.operation_date:%a %d %b %Y}, {r['start']}–{r['close']} ET | {r.operation_type} | {r.security_type} | {b.bucket_label(r.maturity_bucket)} | max {b.format_money(r['max'],usd=True)}")
    period=ops[ops.complete & ops.operation_date.between(start,end)]
    # Actual purchases independently summed for the official calendar date window.
    # A schedule match is deliberately strict; revised or unscheduled operations may differ.
    st.subheader("Refunding-quarter tracker")
    rows=[]
    for purpose in sorted(set(cal.operation_type)|set(period.operation_type)):
        c=joined[joined.operation_type.eq(purpose)]
        p=period[period.operation_type.eq(purpose)]
        future=c[(c.operation_date>=today)&c.schedule_status.isin(["Tentative","Today / awaiting result"])]
        rows.append({"Operation type":purpose,"Tentative max (USD bln)":c["max"].sum()/1e9,"Actual purchases (USD bln)":p.total_par_amt_accepted.sum()/1e9,"Completed max (USD bln)":p.max_par_amt_redeemed.sum()/1e9,"Unused completed (USD bln)":p.unused.sum()/1e9,"Scheduled outstanding max (USD bln)":future["max"].sum()/1e9,"Completed operations":len(p),"Upcoming / pending":len(future)})
    tracker=pd.DataFrame(rows)
    st.dataframe(tracker.style.format({c:"{:.3f}" for c in tracker if "USD bln" in c}),hide_index=True,width="stretch")
    st.caption("Tentative amounts are operation limits, not firm purchase commitments. Actual purchases use completed results in the published calendar window. Unused completed capacity is not assumed to roll forward.")
    st.subheader("Published schedule")
    view=joined.assign(**{"Tentative max (USD bln)":joined["max"]/1e9,"Final max (USD bln)":joined.max_par_amt_redeemed/1e9,"Accepted (USD bln)":joined.total_par_amt_accepted/1e9,"Bucket":joined.maturity_bucket.map(b.bucket_label)})
    view=view.rename(columns={"operation_date":"Operation","announcement_date":"Announcement","settlement_date":"Settlement","start":"Start ET","close":"Close ET","operation_type":"Type","security_type":"Security","schedule_status":"Status"})
    view=view[["Operation","Announcement","Settlement","Start ET","Close ET","Type","Security","Bucket","Tentative max (USD bln)","Final max (USD bln)","Accepted (USD bln)","Status"]]
    st.dataframe(view.style.map(status_css,subset=["Status"]).format({c:"{:.3f}" for c in view if "USD bln" in c},na_rep="—"),hide_index=True,width="stretch",column_config={"Operation":st.column_config.DateColumn(format="YYYY-MM-DD")})
    st.download_button("Download schedule CSV",joined.to_csv(index=False).encode(),"buyback_schedule.csv","text/csv",key="schedule_csv")
    not_matched=period.loc[~period.id.isin(joined.loc[joined.complete.eq(True),"id"])]
    if len(not_matched):
        st.warning(f"{len(not_matched)} completed operation(s) within the calendar window did not match the tentative schedule exactly. Actual purchases still include them.")

heading, refresh = st.columns([5, 1], vertical_alignment="center")
heading.title("US Treasury Buybacks")
if refresh.button("Refresh data", width="stretch"):
    load_operations.clear()
    load_details.clear()
    load_schedule.clear()
    st.rerun()

precision = st.session_state.get("offered_precision", 1)
auto = st.session_state.get("auto_refresh", False)

@st.fragment(run_every=60 if auto else None)
def dashboard():
    with st.spinner("Retrieving Treasury results..."):
        result = get_data(load_operations, "operations", required=True)
    ops, updated = result
    st.caption(f"Last API retrieval: {updated:%d %b %Y %H:%M:%S %Z} · [Treasury source]({b.SOURCE})")
    liquidity, cash = st.tabs(["Liquidity support", "Cash management"])
    with liquidity:
        scope(ops, "Liquidity Support", "liquidity", precision)
    with cash:
        scope(ops, "Cash Management", "cash", precision)

    with st.expander("Schedule, CUSIP analysis & downloads"):
        analysis = st.radio(
            "Additional analysis",
            ["None", "Schedule & quarterly tracker", "CUSIP analysis", "Small value operations", "Download data"],
            horizontal=True, key="additional_analysis", label_visibility="collapsed",
        )
        # Do not request extra datasets on initial load.
        if analysis == "Schedule & quarterly tracker":
            schedule_page(ops)
        elif analysis == "CUSIP analysis":
            cusips(ops)
        elif analysis == "Small value operations":
            scope(ops, "Small Value", "small_value", precision)
        elif analysis == "Download data":
            st.download_button("Download all operations CSV (raw USD)", ops.to_csv(index=False).encode("utf-8"),
                "treasury_buybacks.csv", "text/csv", key="all_ops_download")

dashboard()

with st.expander("Settings & metric definitions"):
    st.checkbox("Auto-refresh every 60 seconds", value=False, key="auto_refresh")
    st.selectbox("Offered headline precision", [1, 2, 3], index=0,
        format_func=lambda v: f"{v} decimal place" + ("s" if v != 1 else ""),
        key="offered_precision")
    st.markdown("""
- **Max:** announced maximum purchase amount. Offered and accepted are par amounts, not cash outlay.
- **Shortfall:** maximum less accepted. **Utilisation:** accepted ÷ maximum.
- **Offer-to-cover:** offered ÷ accepted (selling interest, not Treasury demand).
- **Issues:** accepted / eligible. **Offers below max:** offered below maximum and Treasury bought less than the maximum.
- Historical comparisons match purpose, security and maturity bucket; incomplete results are excluded from comparisons.
- Blue highlights readings above the prior 90th percentile; orange highlights readings below the 10th percentile (at least six observations), or a purchase shortfall.
- API results may lag Treasury's actual release; verify against the official result PDF before publishing.
""")
    st.markdown(f"[Treasury Fiscal Data]({b.SOURCE}) · [Official announcements and results]({b.RELEASES})")
