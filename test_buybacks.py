"""Regression tests using small, explicit mock Treasury records."""
import unittest
import pandas as pd
import buybacks as b

def row(date, maximum=6e9, offered=74103000000, accepted=6e9, issues=7, eligible=42, bucket="10Y to 20Y", purpose="Liquidity Support", security="Nominal Coupons", start="01:40 PM"):
    return dict(operation_date=date,operation_start_time_est=start,
                operation_type=purpose,security_type=security,maturity_bucket=bucket,
                max_par_amt_redeemed=maximum,total_par_amt_offered=offered,
                total_par_amt_accepted=accepted,nbr_issues_accepted=issues,nbr_issues_eligible=eligible)

class BuybackTests(unittest.TestCase):
    def test_exact_user_headline(self):
        r=b.prepare_operations([row("2026-12-22")]).iloc[0]
        self.assertEqual(b.headline(r),"US Treasury Buyback [Liquidity support, 10-20-year, max USD 6bln]: Accepts USD 6bln of 74.1bln offers, accepts 7 of 42 eligible issues")
        self.assertEqual(b.headline(r,3).split(" of ")[1],"74.103bln offers, accepts 7")

    def test_status_and_amounts(self):
        f=b.prepare_operations([row("2026-12-22"),
            row("2026-12-17",maximum=4e9,offered=4893e6,accepted=897e6),
            row("2026-12-16",maximum=4e9,offered=2e9,accepted=1e9),
            row("2026-12-15",accepted="null",issues="null"),
            row("2026-12-14",maximum=4e9,offered=1e9,accepted=0,issues=0)])
        self.assertEqual(f.status.tolist(),["Full purchase","Below maximum","Insufficient offers","Pending / no result","Insufficient offers"])
        self.assertAlmostEqual(f.iloc[1].utilisation,22.425)
        self.assertEqual(f.iloc[1].unused,3103e6)
        self.assertIsNone(b.headline(f.iloc[3]))
        self.assertTrue(pd.isna(f.iloc[4].offer_cover))
        self.assertEqual(f.iloc[4].acceptance_rate,0)
    def test_comparison_excludes_later_incomplete_other_types(self):
        records=[row(f"2026-12-{i:02}",offered=i*1e9) for i in range(1,9)]
        records.extend([row("2026-12-20"),row("2026-12-09",bucket="5Y to 7Y"),row("2026-12-10",accepted=None,issues=None),row("2026-12-11",security="TIPS"),row("2026-12-12",purpose="Cash Management")])
        f=b.prepare_operations(records)
        r=f.loc[f.operation_date.eq(pd.Timestamp("2026-12-08"))].iloc[0]
        c=b.comparison(f,r).set_index("field")
        self.assertEqual(len(b.prior_operations(f,r)),7)
        self.assertEqual(c.loc["total_par_amt_offered","Previous"],7e9)
        self.assertEqual(c.loc["total_par_amt_offered","6-op avg"],4.5e9)
        self.assertEqual(c.loc["total_par_amt_offered","Flag"],"High")

    def test_formatting(self):
        self.assertEqual(b.bucket_label("1MO TO 2Y"),"1-month to 2-year")
        self.assertEqual(b.bucket_label("7.5Y TO 30Y"),"7.5-30-year")
        self.assertEqual(b.format_money(897e6,usd=True),"USD 897mln")
        r=b.prepare_operations([row("2026-12-22",security="TIPS",bucket="1Y to 10Y")]).iloc[0]
        self.assertIn("TIPS 1-10-year",b.headline(r))

    def test_latest_by_tenor_uses_completed_and_distinct_groups(self):
        records = [
            row("2026-12-22"), row("2026-11-20"),
            row("2026-12-23", accepted=None, issues=None),
            row("2026-12-10", bucket="2Y to 3Y"),
            row("2026-12-11", security="TIPS"),
            row("2026-12-12", purpose="Cash Management"),
        ]
        f = b.prepare_operations(records)
        liq = f[f.operation_type.eq("Liquidity Support")]
        actual = b.latest_by_tenor(liq)
        self.assertEqual(actual.maturity_bucket.tolist(), ["10Y TO 20Y", "10Y TO 20Y", "2Y TO 3Y"])
        self.assertEqual(actual.security_type.tolist(), ["Nominal Coupons", "TIPS", "Nominal Coupons"])
        self.assertEqual(actual.operation_date.dt.strftime("%Y-%m-%d").tolist(),
                         ["2026-12-22", "2026-12-11", "2026-12-10"])
        self.assertEqual(len(b.latest_by_tenor(f)), 4)
        self.assertEqual(b.tenor_groups(liq), [
            ("Nominal Coupons", "2Y TO 3Y"),
            ("Nominal Coupons", "10Y TO 20Y"),
            ("TIPS", "10Y TO 20Y"),
        ])

    def test_date_filter_inclusive_and_before_overview(self):
        records = [
            row("2026-12-22"), row("2026-12-01"),
            row("2026-11-30", bucket="2Y to 3Y"),
            row("2026-12-10", bucket="5Y to 7Y"),
            row("2026-12-23", bucket="20Y to 30Y"),
        ]
        f = b.prepare_operations(records)
        dates = b.filter_operation_dates(f, "2026-12-01", "2026-12-10")
        self.assertEqual(dates.operation_date.dt.strftime("%Y-%m-%d").tolist(),
                         ["2026-12-10", "2026-12-01"])
        overview = b.latest_by_tenor(dates)
        self.assertEqual(overview.maturity_bucket.tolist(), ["5Y TO 7Y", "10Y TO 20Y"])
        self.assertTrue(b.filter_operation_dates(f, "2025-01-01", "2025-01-31").empty)
        self.assertEqual(len(b.filter_operation_dates(f)), len(f))
        start, end = b.date_bounds("Last 7 days", "2026-12-22")
        self.assertEqual(str(start.date()), "2026-12-16")
        self.assertEqual(str(end.date()), "2026-12-22")
        self.assertEqual(b.date_bounds("All dates", "2026-12-22"), (None, None))

    def test_schedule_matching(self):
        xml=b'''<BuyBackCalendar><BuybackCalendarName>Test</BuybackCalendarName><StartDate>2026-12-01</StartDate><EndDate>2027-02-01</EndDate><BuybackCalendarDate><PurchaseBucketName>Nominal Coupons 10Y to 20Y</PurchaseBucketName><SecurityType>NOMINAL COUPONS</SecurityType><OperationType>Liquidity Support</OperationType><MinimumPurchaseAmountDollars>0</MinimumPurchaseAmountDollars><MaximumPurchaseAmountDollars>6000000000</MaximumPurchaseAmountDollars><AnnouncementDate>2026-12-21</AnnouncementDate><OperationDate>2026-12-22</OperationDate><SettlementDate>2026-12-23</SettlementDate><OperationStartTimeEasternUS>13:40</OperationStartTimeEasternUS><OperationEndTimeEasternUS>14:00</OperationEndTimeEasternUS></BuybackCalendarDate></BuyBackCalendar>'''
        _,_,_,s=b.parse_schedule(xml)
        f=b.prepare_operations([row("2026-12-22")])
        self.assertEqual(b.matched_schedule(s,f).iloc[0].schedule_status,"Full purchase")
        f=b.prepare_operations([row("2026-12-22",bucket="5Y to 7Y")])
        self.assertTrue(pd.isna(b.matched_schedule(s,f).iloc[0].total_par_amt_accepted))

if __name__=="__main__":
    unittest.main()
