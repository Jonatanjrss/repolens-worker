from __future__ import annotations

import json
import os
import sys


def main() -> None:
    os.environ["REPOLENS_DISABLE_METRICS_SERVER"] = "1"
    from .worker import process_analysis

    process_analysis.send(json.dumps(json.load(sys.stdin)))


if __name__ == "__main__":
    main()
