"""Read the physical U7/U8 paths into the coupled I/O study with KiCad Python."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "verification/boards/legacy/link"))
from extract import checked_graphs, inventory
from reset_channel import COB, MB, check_reset_route, sha

# Socket pin, bond site, fitted driver pin, series component and pulldown.
CHANNELS = {
    8: (1, "U8.12", "R68", "RN20.2"),
    7: (2, "U8.13", "R67", "RN20.1"),
    38: (44, "U7.11", "R61", "RN16.4"),
}


def extract():
    import wx

    wx.Log.EnableLogging(False)
    app = wx.App(False)
    import pcbnew

    _, pins, parts = inventory(pcbnew.LoadBoard(str(MB)))
    _, fingers, _ = inventory(pcbnew.LoadBoard(str(COB)))
    board, carrier, paths = {}, {}, {}
    for socket, (site, source, resistor, tap) in CHANNELS.items():
        start = pins[source]["net"]
        end = pins[f"J1.{socket}"]["net"]
        trace = fingers[f"U101.{socket}"]["net"]
        driver = "SN74LVC245A" if site == 44 else "SN74LVC541A"
        if (
            parts[source.split(".")[0]]["value"] != driver
            or parts[tap.split(".")[0]]["value"] != "10k"
        ):
            raise ValueError(f"Review source or pull changes at {socket}")
        board[start] = {"source": source, "receiver": resistor + ".1"}
        board[end] = {
            "source": resistor + ".2",
            "receiver": f"J1.{socket}",
            "pull_down": tap,
        }
        carrier[trace] = {"source": f"U101.{socket}", "receiver": f"U102.{site}"}
        if any(
            pins[pin]["net"] != net
            for net in (start, end)
            for pin in board[net].values()
        ):
            raise ValueError(f"Review motherboard nets at {socket}")
        if any(fingers[pin]["net"] != trace for pin in carrier[trace].values()):
            raise ValueError(f"Review CoB mapping at {socket}")
        paths[site] = {
            "nets": [start, end, trace],
            "series": float(parts[resistor]["value"]),
        }
    _, graphs = checked_graphs(MB, board)
    check_reset_route(graphs["MOD_reset_n"])
    graphs.update(checked_graphs(COB, carrier)[1])
    del app
    return {
        "paths": paths,
        "graphs": graphs,
        "motherboard_sha256": sha(MB),
        "cob_sha256": sha(COB),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    data = extract()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")
    print(data["paths"])
