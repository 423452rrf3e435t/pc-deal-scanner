# PC Deal Scanner (Windows)

A local Python scanner for new and used PC hardware listings on Skelbiu.lt, Vinted.lt, SS.lv, Osta.ee and OLX.pl. It searches Lithuania first, then Latvia, Estonia and Poland; keeps only recognized direct listing URLs; stores observations in SQLite; and writes a dark browser dashboard to `output\latest.html` after each run, including scans with no results.

## Install and run

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/) and enable **Add Python to PATH**.
2. Extract the project folder anywhere on Windows.
3. Double-click `INSTALL.bat` once to install the Python packages.
4. Double-click `RUN_SCAN.bat` for a single scan. It opens the report only if it exists.
5. Double-click `WATCH.bat` for repeat scans; it stays active until Ctrl+C.

The launchers change to their own project directory, so they also work when launched from a shortcut or another current directory. Output and database folders are created automatically. You can also run `py -3 main.py` or `py -3 main.py --watch` from a terminal in the project folder. Edit `config.yaml` to change search queries, timeouts, intervals or exchange rates.

## Search coverage and limitations

The default query set covers GPUs (NVIDIA and AMD), Intel and Ryzen CPUs, DDR4/DDR5 and ECC memory, motherboards, NVMe/SATA SSDs and HDDs, power supplies, coolers, cases, gaming PCs, servers, workstations, EPYC/Xeon and enterprise components. Search-engine indexing and marketplace public pages vary; a search failure is reported without stopping the rest of the scan. The scanner does not bypass logins, CAPTCHAs or access restrictions. A direct URL that the marketplace blocks from automated reading is marked for manual verification, not discarded as proven-invalid.

Marketplace URL shapes and page status are checked before a row is linked. Bing click-through redirects are decoded, then the destination is validated against a direct listing pattern on one of the five allowed domains. Home, category, search, unrelated and demonstrably expired/sold listings are not reported as active candidates. Marketplace markup can change, so the set of accepted URL shapes may need future maintenance.

## Deal ratings and data

Only explicitly currency-marked prices are extracted. Amounts are normalized to EUR using `config.yaml` exchange rates (PLN is supported). The scanner rates only recognized exact model matches in the same stated condition. It needs at least three other same-model, same-condition listings spanning two marketplaces, or a condition-specific benchmark, before assigning a price verdict. Similar-but-different hardware (for example RTX 4070 Ti and RTX 4070) is not grouped. A very low price is marked **SUSPICIOUS** rather than celebrated; unclear condition, missing price/model, stale listing, or insufficient comparables result in **NEEDS VERIFICATION**. Price history is shown after repeat scans.

The dashboard lists total results, good/excellent deal count, query failures, EUR price, condition, rating, marketplace and available price history. Manually verify exact specification, seller, condition, shipping, availability and payment protection before buying. Ratings are screening signals, not guarantees.

`benchmarks.csv` supports manually reviewed prices with columns `model,currency,reference_price,condition`; condition must be `New` or `Used`. Benchmarks are only applied to the exact uppercase model key and condition. Local state is stored in `data\listings.sqlite3`; the latest report and scan log are under `output\`.

## Tests

Run the offline test suite from the project folder:

```powershell
py -3 -m unittest discover -s tests -v
```
