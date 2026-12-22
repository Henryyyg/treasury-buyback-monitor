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

def table_results(f, key, limit=True):
    if f.empty:
        st.info("No operations match the filters.")
        return
    export = f.copy()
    view = pd.DataFrame({
        "Date": f.operation_date.dt.strftime("%Y-%m-%d"),
        "Type": f.operation_type, "Security": f.security_type,
        "Bucket": f.maturity_bucket.map(b.bucket_label),
        "Max (USD bln)": f.max_par_amt_redeemed / 1e9,
        "Offered (USD bln)": f.total_par_amt_offered / 1e9,
        "Accepted (USD bln)": f.total_par_amt_accepted / 1e9,
        "Unused (USD bln)": f.unused / 1e9,
        "Utilisation (%)": f.utilisation,
        "Offer/cover (x)": f.offer_cover,
        "Offer/capacity (x)": f.offer_capacity,
        "Acceptance (%)": f.acceptance_rate,
        "Accepted issues": f.nbr_issues_accepted,
        "Eligible issues": f.nbr_issues_eligible,
        "Status": f.status,
    })
    count = st.selectbox("Rows to show", [15,30,60,"All"], index=1, key=f"{key}_n") if limit else "All"
    if count != "All":
        view = view.head(count)
    def flag_row(row):
        styles = [""] * len(row)
        if row["Status"] in ("Below maximum","Insufficient offers"):
            for c in ["Accepted (USD bln)","Unused (USD bln)","Utilisation (%)","Status"]:
                styles[row.index.get_loc(c)] = status_css(row["Status"])
        else:
            styles[row.index.get_loc("Status")] = status_css(row["Status"])
        return styles
    # Explicit formats preserve sensible display precision, while CSV retains raw USD.
    formats = {c: "{:,.3f}" for c in view if "USD bln" in c}
    formats.update({c:"{:.2f}" for c in view if "(%)" in c or "(x)" in c})
    formats.update({"Accepted issues":"{:.0f}", "Eligible issues":"{:.0f}"})
    st.dataframe(view.style.apply(flag_row, axis=1).format(formats, na_rep="—"), hide_index=True, width="stretch")
    st.download_button("Download results CSV (raw USD)", export.to_csv(index=False).encode("utf-8"), f"{key}_buybacks.csv", "text/csv", key=f"{key}_csv")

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

def show_operation(ops, r, key, precision):
    st.subheader(f"{b.bucket_label(r.maturity_bucket)} · {r.security_type} · {r.operation_type}")
    st.caption(f"Operation: {r.operation_date:%d %b %Y} | close: {r.get('operation_close_time_est','—')} ET | settlement: {r.get('settlement_date','—')}")
    if r.status in ("Below maximum","Insufficient offers"):
        st.warning(f"{r.status} — Treasury bought {b.format_money(r.unused,usd=True)} less than its maximum ({r.utilisation:.2f}% utilisation).")
    elif r.status == "Full purchase":
        st.success("Full purchase — Treasury accepted its announced maximum.")
    else:
        st.error("Check source values before publishing.")
    cols = st.columns(4)
    for col, field, name in zip(cols[:3], b.AMOUNTS, ["Maximum purchase","Amount offered","Amount accepted"]):
        col.metric(name,b.format_money(r[field],usd=True))
    cols[3].metric("Unused capacity",b.format_money(r.unused,usd=True))
    cols = st.columns(4)
    cols[0].metric("Capacity utilisation",b.format_metric(r.utilisation,"percent"))
    cols[1].metric("Offer-to-cover",b.format_metric(r.offer_cover,"ratio"))
    cols[2].metric("Offer-to-capacity",b.format_metric(r.offer_capacity,"ratio"))
    cols[3].metric("Issues accepted",f"{int(r.nbr_issues_accepted)} / {int(r.nbr_issues_eligible)}")
    st.markdown("**Headline**")
    st.code(b.headline(r,precision),language=None,wrap_lines=True)
    st.caption("Copy using the code box's copy icon. Offered-amount rounding is display only; calculations use unrounded data.")
    comp = b.comparison(ops,r).set_index("field")
    prior = b.prior_operations(ops,r)
    recap = (f"BUYBACK: Treasury accepted {b.format_money(r.total_par_amt_accepted,usd=True)} of {b.format_money(r.total_par_amt_offered,usd=True)} offered "
             f"in its {b.bucket_label(r.maturity_bucket)} {'TIPS ' if r.security_type=='TIPS' else ''}{r.operation_type.lower()} buyback "
             f"(max. {b.format_money(r.max_par_amt_redeemed,usd=True)}). Offer-to-cover was {b.format_metric(r.offer_cover,'ratio')}")
    if len(prior):
        cv = comp.loc["offer_cover"]
        recap += f" (prev. {b.format_metric(cv.Previous,'ratio')}, {min(6,len(prior))}-operation avg. {b.format_metric(cv['6-op avg'],'ratio')})"
    recap += f", while utilisation was {r.utilisation:.2f}%. Treasury accepted {int(r.nbr_issues_accepted)} of {int(r.nbr_issues_eligible)} eligible issues."
    if r.status in ("Below maximum","Insufficient offers"):
        recap += f" Purchases fell short of the maximum by {b.format_money(r.unused,usd=True)}."
    with st.expander("Copy recap"):
        st.code(recap, language=None,wrap_lines=True)
    links = [("Official result PDF","results_pdf"),("Final announcement","final_ann_pdf"),("Preliminary announcement","preliminary_ann_pdf")]
    st.markdown(" · ".join(f"[{title}]({b.release_url(r,k)})" for title,k in links if b.release_url(r,k)))
    show_comparison(ops,r,key)
    show_charts(ops,r,key)

def scope(ops, scope_name, key, precision):
    f = ops.copy()
    if scope_name=="Liquidity support":
        f=f[f.operation_type.eq("Liquidity Support")]
    elif scope_name=="Cash management":
        f=f[f.operation_type.eq("Cash Management")]
    elif scope_name=="TIPS":
        f=f[f.security_type.eq("TIPS")]
    if f.empty:
        st.info("No results in this category.")
        return
    a,c,d = st.columns(3)
    typ = a.selectbox("Operation type",["All"]+sorted(f.operation_type.unique()),key=f"{key}_type")
    if typ!="All": f=f[f.operation_type.eq(typ)]
    sec = c.selectbox("Security type",["All"]+sorted(f.security_type.unique()),key=f"{key}_sec")
    if sec!="All": f=f[f.security_type.eq(sec)]
    bucket=d.selectbox("Maturity bucket",["All"]+sorted(f.maturity_bucket.unique()),format_func=lambda x:x if x=="All" else b.bucket_label(x),key=f"{key}_bucket")
    if bucket!="All": f=f[f.maturity_bucket.eq(bucket)]
    selected=select_operation(f,key)
    if selected is not None:
        show_operation(ops,selected,key,precision)
    st.subheader("Buyback results")
    table_results(f,key)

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

st.title("US Treasury Buyback Monitor")
st.caption("Official Treasury Fiscal Data • Modern buyback programme (2024–present)")
a,c,d=st.columns([1,1,2])
if a.button("Refresh Treasury data",type="primary"):
    load_operations.clear()
    load_details.clear()
    load_schedule.clear()
    st.rerun()
precision=c.selectbox("Offered headline precision", [1,2,3],format_func=lambda v:f"{v} decimal place"+("s" if v!=1 else ""),index=0)
auto=d.checkbox("Auto-refresh every 60 seconds",value=False)
with st.expander("How to read the buyback metrics"):
    st.markdown("""
- **Maximum purchase:** announced upper limit of par Treasury is prepared to repurchase.
- **Offered / accepted:** total par submitted / bought. Amounts are face value, not cash outlay.
- **Capacity utilisation:** accepted ÷ maximum. **Unused capacity:** maximum less accepted.
- **Offer-to-cover:** offered ÷ accepted. **Offer-to-capacity:** offered ÷ maximum. A high value indicates selling interest, not Treasury demand.
- **Offer acceptance rate:** accepted ÷ offered. **Issue acceptance rate:** accepted issues ÷ eligible issues.
- **Below maximum:** accepted below maximum despite offers at least equal to maximum. **Insufficient offers:** offers below maximum and purchase below maximum. Neither flag alone explains why Treasury declined offers.
- Historical comparisons use matching operation purpose, security type and maturity bucket; they exclude incomplete results and use only observations earlier than the selected operation. Blue is unusually high and orange unusually low; shortfalls are always highlighted. No ratio is shown when its denominator is zero.
""")
    st.markdown(f"[Treasury Fiscal Data]({b.SOURCE}) · [TreasuryDirect buyback announcements]({b.RELEASES})")

@st.fragment(run_every=60 if auto else None)
def dashboard():
    with st.spinner("Retrieving Treasury results..."):
        result=get_data(load_operations,"operations",required=True)
    ops,updated=result
    last=ops.loc[ops.complete,"operation_date"].max()
    st.caption(f"Last successful API retrieval: {updated:%d %b %Y %H:%M:%S %Z} • Latest completed operation: {last:%d %b %Y}. Publication timing depends on Treasury; refresh is not a guarantee of immediate release.")
    tabs=st.tabs(["Overview","Liquidity support","Cash management","TIPS","CUSIP analysis","Schedule"])
    for tab,title,key in zip(tabs[:4],["Overview","Liquidity support","Cash management","TIPS"],["all","liquidity","cash","tips"]):
        with tab:
            scope(ops,title,key,precision)
    with tabs[4]:
        cusips(ops)
    with tabs[5]:
        schedule_page(ops)

dashboard()
