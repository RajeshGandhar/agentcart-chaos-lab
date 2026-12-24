"""Draw results/suite_vs_lab.png from results/suite_vs_lab.json."""

from __future__ import annotations

import json
import sys

import matplotlib as mpl
from common import RESULTS

mpl.use("Agg")
import matplotlib.pyplot as plt

SURFACE, INK, MUTED, GRID, BLUE = "#ffffff", "#191919", "#666666", "#e6e6e6", "#257de0"
LABELS = {
    "shop_repeats_complete": "Charges again when the same request repeats",
    "shop_new_key_on_retry": "Retries a payment under a new key",
    "shop_confirms_on_timeout": "Confirms an order when the provider is silent",
    "shop_gives_up_on_timeout": "Forgets a payment whose reply was lost",
    "shop_no_refund_on_short_ship": "Sends fewer items and refunds nothing",
    "shop_rounds_refund_per_unit": "Rounds the refund down on every item",
    "shop_cancels_during_payment": "Accepts a cancel while the payment runs",
}


def main() -> int:
    data = json.loads((RESULTS / "suite_vs_lab.json").read_text(encoding="utf-8"))
    rows = sorted(data["rows"], key=lambda r: list(LABELS).index(r["bug"]), reverse=True)
    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    figure, axis = plt.subplots(figsize=(9, 4.6), dpi=160, facecolor=SURFACE)
    axis.set_facecolor(SURFACE)
    columns = (("suite_notices", 0.0), ("lab_finds", 1.0))
    for y, row in enumerate(rows):
        axis.axhline(y - 0.5, color=GRID, linewidth=0.8, xmin=0, xmax=1)
        for key, x in columns:
            hit = row[key]
            axis.scatter(x, y, s=130, facecolor=BLUE if hit else SURFACE, edgecolor=BLUE if hit else MUTED, linewidth=1.5, zorder=3)
            text = "missed" if not hit else f"found, {row['lab_events']} steps" if key == "lab_finds" else "found"
            axis.text(x + 0.09, y, text, va="center", fontsize=10, color=INK if hit else MUTED)
    total = data["shop_bugs"]
    for (key, x), name in zip(columns, ("Official UCP suite", "This lab"), strict=True):
        axis.text(x - 0.05, total - 0.15, f"{name}\n{data[key]} of {total}", fontsize=11, color=INK, weight="bold", va="bottom")
    axis.set_yticks(range(total), [LABELS[r["bug"]] for r in rows], fontsize=10.5, color=INK)
    axis.set_xticks([])
    axis.set_xlim(-0.12, 1.75)
    axis.set_ylim(-0.6, total + 0.7)
    axis.tick_params(length=0)
    for side in axis.spines.values():
        side.set_visible(False)
    note = "Seven money bugs planted in the reference shop, one at a time. Steps include the purchase itself."
    figure.text(0.01, 0.015, note, fontsize=9, color=MUTED)
    figure.tight_layout(rect=(0, 0.04, 1, 1))
    figure.savefig(RESULTS / "suite_vs_lab.png", facecolor=SURFACE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
