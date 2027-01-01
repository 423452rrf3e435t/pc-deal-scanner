import argparse
from pcdeal.scanner import run_once, watch
p = argparse.ArgumentParser(description="Local PC hardware deal scanner")
p.add_argument("--watch", action="store_true", help="repeat scans using config interval")
args = p.parse_args()
watch() if args.watch else run_once()
