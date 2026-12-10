import argparse
import json
from pathlib import Path
from .scanner import run_scan

def main():
    parser = argparse.ArgumentParser(prog="id3-analyzer")
    parser.add_argument("command", choices=["scan"])
    parser.add_argument("--config", default="config/library.json")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if config.get("read_only") is not True:
        raise SystemExit("SICUREZZA: read_only deve essere true")
    run_scan(config)

if __name__ == "__main__":
    main()
