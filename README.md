# PC Deal Scanner

**A Windows-focused project for finding PC hardware listings across Baltic and Polish marketplaces.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/423452rrf3e435t/pc-deal-scanner?display_name=tag)](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/latest)

> **Windows download:** [Open Releases and download the latest `PC-Deal-Scanner-Windows.zip`](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/latest).
>
> The default branch is a simple landing page: the project files and Windows package are distributed in Releases.

## What it does

PC Deal Scanner searches public web results for PC hardware listings, extracts listing details when available, applies a cautious price-comparison heuristic, and is designed to create a local HTML dashboard with SQLite history.

### Marketplace coverage

| Marketplace | Country |
|---|---|
| [Skelbiu.lt](https://www.skelbiu.lt/) | Lithuania |
| [Vinted.lt](https://www.vinted.lt/) | Lithuania |
| [SS.lv](https://www.ss.lv/) | Latvia |
| [Osta.ee](https://www.osta.ee/) | Estonia |
| [OLX.pl](https://www.olx.pl/) | Poland |

Searches use public Bing results. Coverage depends on search indexing and marketplace page access; listings are not guaranteed to appear.

### Hardware search categories

The project’s search terms and model recognizer cover NVIDIA RTX graphics cards, selected AMD Radeon cards, Ryzen and Intel processors, DDR4/DDR5 and ECC memory, motherboards, SSD/NVMe storage, power supplies, and selected server/workstation hardware such as EPYC and Xeon components. Exact query coverage can vary by marketplace.

## Deal scoring

The current package uses a simple heuristic: recognized models are grouped by model text and currency; prices are compared with an optional user benchmark or, when at least three prices are present, the same-scan median. Prices at or below 75% of the reference are labeled **Good deal**, up to 90% **Worth checking**, up to 110% **Fair price**, and higher prices **Expensive**. Missing comparison data is marked **Needs comparison**; missing prices are **Price unverified**.

This is not a verified appraisal. Model recognition is approximate, and condition, exact specifications, seller reliability, availability, shipping, and hardware health need independent checking before purchase.

## Windows setup

1. Download the latest Windows ZIP from [Releases](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/latest) and extract it.
2. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/), with **Add Python to PATH** enabled.
3. Run `INSTALL.bat` from the extracted folder.
4. `RUN_SCAN.bat` starts a single scan; `WATCH.bat` starts repeat scans and is intended to stop with Ctrl+C.
5. The expected report location is `output\latest.html`.

The package also accepts `py -3 main.py` for one run and `py -3 main.py --watch` for monitoring from PowerShell in the extracted folder.

> [!WARNING]
> The currently published `v1.0.0` package is an alpha snapshot with a known startup blocker: `run_once()` calls `setup_db()`, which is not defined in that source. A scan therefore stops before report generation. Check the release notes before downloading; a successful scan is not verified for this package.

## Configuration and benchmarks

The release package includes `config.yaml` for search queries, scan interval, request timeout and currency rates. `benchmarks.csv` accepts trusted local reference values in this format:

```csv
model,currency,reference_price
RTX 4070,EUR,450
```

Use the model spelling recognized by the package. Do not put credentials or private data in configuration.

## Limitations

- Search results are incomplete and may change or disappear as search engines re-index pages.
- Marketplace HTML, URL formats and anti-bot controls can change or block automated requests.
- The scanner does not bypass login pages, CAPTCHAs, access restrictions or private listings.
- A URL pattern match does not prove a listing is available or trustworthy.
- Deal ratings are only screening hints; verify details directly with the seller.

## License and contributions

Licensed under the [MIT License](LICENSE). The main branch intentionally contains only this README and the license; download the project files from Releases. For project feedback, use GitHub Issues. Contributions can be proposed through pull requests when source is available in the repository history.
