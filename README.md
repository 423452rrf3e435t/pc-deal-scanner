# PC Deal Scanner

**A local Windows tool for discovering PC hardware listings across Baltic and Polish marketplaces.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![GitHub release](https://img.shields.io/github/v/release/423452rrf3e435t/pc-deal-scanner?display_name=tag)](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/latest)

PC Deal Scanner searches public web results for hardware listings, filters candidate links to supported marketplace domains, and writes a local dark-mode HTML report with extracted prices and a SQLite history.

> [!WARNING]
> **The current `main` snapshot has a known startup blocker:** `run_once()` calls `setup_db()`, but `setup_db` is not defined in that branch. As a result, `RUN_SCAN.bat` currently cannot complete a scan or create the report. This release documents and packages the code as it exists on `main`; it does not claim that the scanner is operational. Fixing scanner behavior is outside this documentation-and-release update.

## What it does

- Searches public Bing results using the terms in `config.yaml`.
- Attempts to decode Bing click-through links and filter results to marketplace listing paths.
- Extracts explicitly marked prices where search-result or listing-page text makes them available.
- Identifies a selection of common GPU, CPU, memory and server/workstation model names.
- Compares recognized model prices with an optional local benchmark or a same-scan median.
- Generates a local HTML report and is designed to retain listing observations in SQLite.
- Offers one-shot and repeat-scan Windows launchers.

## Marketplaces

| Marketplace | Country | Search coverage |
|---|---|---|
| [Skelbiu.lt](https://www.skelbiu.lt/) | Lithuania | RTX graphics cards, Ryzen processors, DDR5, motherboards, storage and power supplies |
| [Vinted.lt](https://www.vinted.lt/) | Lithuania | Graphics cards, processors, DDR5, motherboards and SSDs |
| [SS.lv](https://www.ss.lv/) | Latvia | Selected RTX, Ryzen and DDR5 searches |
| [Osta.ee](https://www.osta.ee/) | Estonia | General graphics card and computer-component searches |
| [OLX.pl](https://www.olx.pl/) | Poland | Selected graphics-card and processor searches |

Search engines do not index every listing. These are discovery sources, not a guarantee of complete marketplace coverage.

## Hardware categories

The current query set covers or looks for:

- **Graphics:** NVIDIA GeForce RTX; some Radeon RX and professional RTX models appear in model recognition.
- **Processors:** AMD Ryzen and selected Intel Core families.
- **Memory and boards:** DDR4/DDR5 terms, RAM and motherboards.
- **Storage and power:** SSD, NVMe and PSU-related terms.
- **Servers and workstations:** selected EPYC, Xeon, ECC and server/workstation searches.
- **Systems and components:** general PC parts and computer-component listings.

Coverage varies by marketplace and query. The configuration is editable; the list above describes search targets, not guaranteed results or exhaustive model support.

## Deal scoring

The current implementation uses an intentionally simple heuristic:

1. It groups listings by the model string it recognizes and by currency.
2. With a benchmark in `benchmarks.csv`, it compares the asking price to that reference. Otherwise, it uses the median of same-scan prices when at least three prices are present in that group.
3. At or below **75%** of the reference is shown as **Good deal**; up to **90%** as **Worth checking**; up to **110%** as **Fair price**; higher as **Expensive**.
4. Without a usable reference, it shows **Needs comparison**. Missing prices are **Price unverified**.

The current code does **not** establish that listings are the same condition, and its model recognition is approximate. A label is not an appraisal or a safety check. Confirm the exact model, condition, seller, availability, shipping, and price on the marketplace before making a purchase.

## Install on Windows

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/). During setup, enable **Add Python to PATH**.
2. Download or extract this repository to a folder you can find, for example `C:\PC-Deal-Scanner`.
3. Open the extracted folder and double-click **`INSTALL.bat`**. It installs the packages listed in `requirements.txt` and creates the `data` and `output` folders.
4. If Windows asks, allow Python to run. Keep an internet connection available for package installation and public web searches.

The scanner does not currently set up a virtual environment; dependencies are installed into the selected Python installation.

## Run a scan

After installation, **`RUN_SCAN.bat`** starts one scan. You can also open PowerShell in the project folder and run:

```powershell
py -3 main.py
```

The expected report path is `output\latest.html`. **On the current `main` snapshot, the startup blocker described above prevents the scan from reaching report generation.**

## Continuous monitoring

Double-click **`WATCH.bat`**, or run:

```powershell
py -3 main.py --watch
```

Watch mode repeats scans using `scan_interval_minutes` (30 minutes by default) and is intended to stop with **Ctrl+C**. On the current `main` snapshot each scan encounters the startup blocker; a successful monitoring run is not verified.

## What the report is intended to show

The current report template has these columns:

| Listing | Price | Condition | Verdict | Compared with | Availability |
|---|---:|---|---|---|---|
| Example listing title *(illustrative only)* | `€450.00` *(example)* | Used | Needs comparison | — | Check seller page |

This row is a **format illustration**, not a real listing or scan result. The actual report cannot currently be generated by the unmodified `main` snapshot because of the startup issue above.

## Configuration and benchmarks

Edit `config.yaml` to customize:

- `search_queries`: the public web searches to run.
- `scan_interval_minutes`: the repeat interval for watch mode.
- `max_results_per_query`: the requested result count.
- `request_timeout_seconds`: the HTTP request timeout.
- `currencies`: exchange-rate values used by the current configuration (EUR, PLN and USD are present by default).

Add your own reference prices to `benchmarks.csv`:

```csv
model,currency,reference_price
RTX 4070,EUR,450
```

Use a trusted reference and the model spelling used by the scanner. Benchmarks and listing observations are local files; do not put credentials or private data in configuration.

## Limitations

- Search depends on Bing indexing, result markup and network availability; results can be incomplete or empty.
- Marketplace pages and anti-bot rules change. A site may block automated requests, hide price details, or require sign-in.
- The scanner does not bypass logins, CAPTCHAs, access restrictions or private pages.
- Link filtering and page parsing use patterns that can become outdated. A matching URL does not prove a listing is active or legitimate.
- Listing condition, exact specifications, seller reputation, shipping, payment protection and hardware health require independent verification.
- Deal scores are simple price comparisons, not financial advice or a guarantee of value.
- The main-branch startup defect described at the top currently prevents a complete scan.

## Project files

| File or folder | Purpose |
|---|---|
| `main.py` | Command-line entry point |
| `pcdeal/scanner.py` | Search, parsing, scoring and report implementation |
| `config.yaml` | Search terms and runtime settings |
| `benchmarks.csv` | Optional local reference prices |
| `INSTALL.bat`, `RUN_SCAN.bat`, `WATCH.bat` | Windows setup and launchers |
| `data\` | Intended local SQLite history |
| `output\` | Intended HTML report and scanner log |

## License and contributions

PC Deal Scanner is licensed under the [MIT License](LICENSE). Contributions are welcome: open an issue to report a problem or propose an improvement, and submit a pull request with a focused change and clear validation notes. Do not include credentials, private listing data or generated databases in contributions.
