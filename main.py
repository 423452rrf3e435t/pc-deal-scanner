import argparse
from pcdeal import __version__
from pcdeal.scanner import run_once, watch


def main(argv=None, scan=run_once, watch_runner=watch):
    parser = argparse.ArgumentParser(description=f"PC Deal Scanner {__version__}")
    parser.add_argument("--watch", action="store_true", help="repeat scans using config interval")
    args = parser.parse_args(argv)
    try:
        watch_runner() if args.watch else scan()
    except KeyboardInterrupt:
        print("\nScan interrupted.")
        return 130
    except Exception as error:
        print(f"Scanner failed: {type(error).__name__}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
