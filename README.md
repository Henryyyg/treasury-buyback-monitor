# US Treasury Buyback Monitor

A Streamlit dashboard for the modern Treasury securities buyback programme, from 2024 onward. Uses the Treasury Fiscal Data API for aggregates and individual securities and the official tentative calendar XML for the current refunding quarter. No API key or secrets needed.

## Deploy on Streamlit Community Cloud

1. Go to https://share.streamlit.io/ and choose **Create app**.
2. Select this repository, the main branch and **app.py**.
3. Deploy. Streamlit installs dependencies from requirements.txt.

For local use: install dependencies with python -m pip install -r requirements.txt, then run streamlit run app.py.

## Features

- Two main tabs: liquidity support and cash management. The default view has one latest completed result per tenor/security bucket (nominal coupons and TIPS kept separate); both overview and history are sorted newest-first. The tenor dropdown switches to operation history, and the date-range filter (including custom dates) applies to both; by default all dates are included.
- Historical comparisons, charts and recap generation are available in the selected tenor's expandable section. Schedule, CUSIP analysis, small value operations and full CSV download are available on demand below the main tables.
- Maximum par purchase amount, offers, purchases, unused capacity (in raw USD), and automatic shortfall flags.
- Compare results only with preceding completed operations of the same operation type, security type and maturity bucket. Six-operation average excludes selected result; sample sizes are shown. Blue/orange historical flags use strict prior 90th/10th percentile crossings (at least six observations).
- Copyable headline in Newsquawk format, with configurable offered-amount rounding (default one decimal). Accepted and maximum amounts retain up to three decimals. Calculations are not rounded.
- CUSIP-level purchases, accepted prices, remaining maturity and allocation; cumulative CUSIP purchases.
- Actual purchases and unused capacity by type in the official refunding-calendar window; upcoming tentative buybacks shown separately.
- Manual refresh and optional one-minute automatic refresh. Treasury data can lag official releases; last successful API retrieval is explicitly shown. Direct announcement/result links enable cross-checking.
- CSV downloads. Aggregate monetary fields are par amounts in USD, not settlement cash.

## Data sources

- https://fiscaldata.treasury.gov/datasets/treasury-securities-buybacks/
- https://www.treasurydirect.gov/auctions/announcements-data-results/buy-backs/
- https://home.treasury.gov/system/files/221/Tentative-Buyback-Schedule.xml

Run calculation regression tests with python -m unittest -v test_buybacks.py.

Missing/cancelled results are not zero purchases. Tentative maximums are not firm purchase commitments. For release-time use, verify the official result especially when the API is stale or detail data do not reconcile. Historical ratios describe selling interest and are not automatically trading signals.
