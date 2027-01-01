# PC Deal Scanner 2.0.0

**A cautious Windows scanner for PC hardware listings across the Baltic states and Poland.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/423452rrf3e435t/pc-deal-scanner?display_name=tag)](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/latest)

## Download

[**Download PC-Deal-Scanner-Windows-v2.0.0.zip**](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/download/v2.0.0/PC-Deal-Scanner-Windows-v2.0.0.zip) · [Browse all releases](https://github.com/423452rrf3e435t/pc-deal-scanner/releases)

The `main` branch is intentionally a clean landing page with only this README and the MIT license. The complete application, configuration, tests, and Windows package are published in GitHub Releases.

## What it does

PC Deal Scanner searches public Bing results, keeps only recognized direct listing URLs, extracts listing details when accessible, and creates a local dark HTML dashboard with EUR-normalized prices and SQLite price history. It records per-source search results and failures instead of claiming a marketplace is available when it cannot verify that.

### Supported marketplaces

| Marketplace | Country |
|---|---|
| [Skelbiu.lt](https://www.skelbiu.lt/) | Lithuania (searched first) |
| [Vinted.lt](https://www.vinted.lt/) | Lithuania |
| [SS.lv](https://www.ss.lv/) | Latvia |
| [Osta.ee](https://www.osta.ee/) | Estonia |
| [OLX.pl](https://www.olx.pl/) | Poland |

### Hardware

Searches cover NVIDIA and AMD graphics cards; Intel Core, Ryzen, EPYC, and Xeon processors; DDR4/DDR5 and ECC RAM; motherboards and server boards; NVMe/SATA SSDs and HDDs; power supplies, coolers, cases, complete gaming PCs, servers, workstations, and enterprise components.

## Version 2.0.0

The upgrade adds SQLite migration and price history, canonical listing deduplication, stricter URL and Bing-redirect validation, more hardware model recognition, per-marketplace search reporting, partial-failure handling, and an interactive dashboard with filters and sorting. Windows launchers create and use a project-local Python environment. The release includes an offline automated test suite.

## Deal ratings

Comparisons require the same recognized model and condition. The reference is a configured condition-specific benchmark or a median from at least three other exact-model listings across two or more marketplaces. Stale, unclear, damaged, incomplete, or poorly supported listings require manual verification; unusually low prices are marked **SUSPICIOUS** rather than treated as bargains. EUR conversion rates, including PLN, are configurable.

Ratings are screening hints, not appraisals. Verify item condition, exact specifications, seller, availability, shipping, and payment protections yourself.

## Install on Windows

1. Download and extract the [v2.0.0 Windows ZIP](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/download/v2.0.0/PC-Deal-Scanner-Windows-v2.0.0.zip).
2. Install Python 3.11 or newer and enable **Add Python to PATH**.
3. Run `INSTALL.bat` once to create `.venv` and install dependencies.
4. Run `RUN_SCAN.bat` for one scan or `WATCH.bat` for continuous monitoring; press **Ctrl+C** to stop watch mode.

The dashboard is written to `output\latest.html`; local listing history is stored in `data\listings.sqlite3`. Edit `config.yaml` to change search terms, timing, and exchange rates. See the release README for configuration, scoring, tests, and troubleshooting details.

## Limitations

Coverage depends on public search indexing and marketplace page access. Search markup and listing URL patterns may change; a valid-looking URL does not prove that a listing is live. The scanner does not bypass login, CAPTCHA, or anti-bot controls. Confirm important listing details manually.

> **Historical release:** `v1.0.0` is preserved unchanged and contains its documented startup defect. Download **v2.0.0** for the repaired application.

## License

[MIT](LICENSE)