"""Check public part codes only. No project data is sent to the catalog."""

import argparse
import csv
import json
import math
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

URL = "https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail?componentCode="
BOM = Path("hardware/boards/shohin/bom.csv")
OUT = Path("build/boards/shohin/stock.csv")


def lookup(code):
    if not re.fullmatch(r"C[0-9]+", code):
        raise ValueError(code)
    for delay in (0, 2, 5):
        time.sleep(delay)
        try:
            raw = subprocess.check_output(["curl", "-qfsS", "--max-time", "20", URL + code])
            data = json.loads(raw).get("data")
            if isinstance(data, dict) and data.get("componentCode"):
                return data
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
    return None


def check(row, part, count, hand_u11=False):
    code = row["LCSC"]
    qty = int(row["Quantity"]) * count
    hand = row["Assembly"] == "Hand fit" or (hand_u11 and row["Designator"] == "U11")
    result = {
        "code": code,
        "refs": row["Designator"],
        "mpn": row["MPN"],
        "quantity": qty,
        "screen": None,
        "stock": None,
        "presale": None,
        "margin": None,
        "status": "lookup unavailable",
        "utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": URL + code,
    }
    if part is None:
        return result
    # A conservative allowance for minimum placement and attrition. JLCPCB
    # determines actual consumption and allocation during assembly matching.
    need = qty
    if not hand:
        need = max(qty, part["leastNumber"], part["leastPatchNumber"])
        need += max(part["lossNumber"], math.ceil(qty * part["largeUsageLossRatio"]))
    stock = min(part["stockCount"], part["overseasStockCount"])
    presale = part["canPresaleNumber"]
    status = "ok"
    if (part["componentCode"], part["componentModelEn"], part["componentBrandEn"]) != (
        code,
        row["MPN"],
        row["Manufacturer"],
    ):
        status = "identity mismatch"
    elif hand:
        status = "source separately"
    elif part["assemblyProcess"] != "SMT" or part["componentStatus"] != "yes" or part.get("needAuditFlag"):
        status = "check process"
    elif stock < need:
        status = "short"
    elif presale < need:
        status = "confirm allocation"
    result.update(screen=need, stock=stock, presale=presale, margin=stock - need, status=status)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boards", type=int, default=3)
    parser.add_argument("--hand-fit-u11", action="store_true", help="Use the alternate factory parts list")
    args = parser.parse_args()
    boards = args.boards
    if boards < 1:
        parser.error("Use a positive board count")
    with BOM.open() as f:
        rows = list(csv.DictReader(f))
    with ThreadPoolExecutor(max_workers=2) as pool:
        checks = [
            check(r, p, boards, args.hand_fit_u11)
            for r, p in zip(rows, pool.map(lookup, [r["LCSC"] for r in rows]))
        ]
    checks.sort(
        key=lambda x: (x["status"] in ("ok", "source separately"), x["margin"] is not None, x["margin"])
    )
    out = OUT.with_name("stock-hand-fit-u11.csv") if args.hand_fit_u11 else OUT
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=checks[0])
        writer.writeheader()
        writer.writerows(checks)
    for item in checks[:6]:
        print(
            item["refs"],
            item["code"],
            item["stock"],
            "stock,",
            item["presale"],
            "presale,",
            item["screen"],
            "screen,",
            item["status"],
        )
    issues = [r["code"] for r in checks if r["status"] not in ("ok", "source separately")]
    if issues:
        raise SystemExit(f"Check {', '.join(issues)} in {out}")
    print(
        f"{sum(r['status'] == 'ok' for r in checks)} factory lines cleared for {boards} boards. No reservation. {out}"
    )


if __name__ == "__main__":
    main()
