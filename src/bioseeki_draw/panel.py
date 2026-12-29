"""Private stdio bridge for the DeepSeek Harness sidebar."""
import argparse
import json
from pathlib import Path
import sys
from .bridge import dispatch, bundle
from .files import Files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    store = Files(args.root, args.data_dir)
    for line in sys.stdin.buffer:
        item = json.loads(line)
        result = ({"html":bundle("deepseek")} if item["name"] == "app_bundle"
                  else dispatch(store, item["name"], item.get("arguments", {})))
        print(json.dumps({"id":item["id"], "result":result}), flush=True)


if __name__ == "__main__":
    main()
