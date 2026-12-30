"""Local administrator command. Raw service credentials never go to stdout."""

import argparse

from backend import db
from backend.extensions import issue


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    key = issue(db.engine(), args.run, args.revoke)
    path = db.ROOT / "data" / f"sdk-{args.run}.key"
    if key:
        path.parent.mkdir(exist_ok=True)
        path.write_text(key, encoding="ascii")
        path.chmod(0o600)
        print(f"Credential saved in {path}. This replaces prior access to this run.")
    else:
        path.unlink(missing_ok=True)
        print("SDK access revoked.")


if __name__ == "__main__":
    main()
