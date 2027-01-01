# PC Deal Scanner (Windows)

A local scanner for second-hand and new PC hardware listings. It searches public marketplace search results, extracts direct listing URLs and prices where possible, compares asking prices against comparable listings found in the same scan, and writes a local HTML report + SQLite history.

## Important limitations
- Marketplace HTML and anti-bot rules change. A source may temporarily fail or return incomplete results.
- It does not bypass logins, CAPTCHAs, access controls, or private Marketplace pages.
- A listing is only called a **good deal** when enough comparable listings were found or you supplied a benchmark. Otherwise it says **Needs comparison** rather than inventing a verdict.
- Prices and listing availability must be checked on the seller's page before purchase. Shipping, buyer protection, condition, scams and GPU defects are not fully inferable from a listing title.

## Install (Windows 10/11)
1. Install Python 3.11+ from https://www.python.org/downloads/ (enable **Add Python to PATH**).
2. Extract this ZIP to a folder, e.g. `C:\PC-Deal-Scanner`.
3. Double-click `INSTALL.bat`.
4. Edit `config.yaml` if you want to add/remove search terms or marketplaces.
5. Double-click `RUN_SCAN.bat` for one scan, or `WATCH.bat` for repeated scans every 30 minutes.
6. Open `output\latest.html`.

## What it searches
Default public web search queries cover Skelbiu.lt, Vinted.lt, SS.lv, OLX.pl and Osta.ee. Bing tracking redirects are decoded and only recognized direct listing URL patterns are accepted; homepage/category/search-engine links are discarded. Search engines may not index every listing.

## How deal scoring works
1. The scanner groups listings by detected model (e.g. RTX 4070, Ryzen 7 3700X).
2. If at least 3 prices are found for the same model in the same currency, it compares each price to the median. Under 75% of median = **Good deal**; 75–90% = **Worth checking**; otherwise **Fair/expensive**.
3. You can provide `benchmarks.csv` with your own reference prices. A listing below 75% of the benchmark is **Good deal**.
4. Results with no comparable price data are marked **Needs comparison**. This is intentional: no fake bargain claims.

## Files
- `config.yaml`: search terms, marketplaces, scan interval.
- `benchmarks.csv`: optional reference prices (model,currency,reference_price).
- `output/latest.html`: latest report.
- `data/listings.sqlite3`: local listing history.
- `RUN_SCAN.bat`, `WATCH.bat`, `INSTALL.bat`: Windows launchers.

## Notes
The scanner uses search-engine result pages as discovery sources. It does not promise complete marketplace coverage. If Bing changes its markup or blocks requests, the scan may return zero listings; it will no longer mistake Bing redirect links for listings. Vinted and other sites may hide prices or block automated page reads; such rows are retained as price-unverified rather than guessed.
