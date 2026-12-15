#!/usr/bin/env python3
"""Score a YOLO checkpoint on exact captcha-string accuracy.

Runs Darknet's `detector test -ext_output` on every validation image, parses
the raw detections, and compares the predicted captcha string against the
image filename stem. Supports three post-processing strategies so model quality
can be separated from ocr.js behaviour.
"""

from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

OLD_RE = re.compile(
    r"^\s*(?P<label>\S+):\s*(?P<conf>[\d.]+)%"
    r"(?:\s*\(left_x:\s*(?P<x>-?\d+(?:\.\d+)?)\s+"
    r"top_y:\s*(?P<y>-?\d+(?:\.\d+)?)\s+"
    r"width:\s*(?P<w>-?\d+(?:\.\d+)?)\s+"
    r"height:\s*(?P<h>-?\d+(?:\.\d+)?)\))?\s*$"
)

NEW_RE = re.compile(
    r"^\s*(?P<label>\S+)\s+c=(?P<conf>[\d.]+)%"
    r"(?:\s+x=(?P<x>-?\d+(?:\.\d+)?))?"
    r"(?:\s+y=(?P<y>-?\d+(?:\.\d+)?))?"
    r"(?:\s+w=(?P<w>-?\d+(?:\.\d+)?))?"
    r"(?:\s+h=(?P<h>-?\d+(?:\.\d+)?))?\s*$"
)


@dataclass
class Detection:
    label: str
    conf_text: str
    conf: float
    x: Optional[float]
    y: Optional[float]
    w: Optional[float]
    h: Optional[float]
    order: int


def detection_from_fields(fields: dict[str, str], order: int) -> Detection:
    def number(name: str) -> Optional[float]:
        value = fields.get(name)
        return float(value) if value is not None else None

    return Detection(
        label=fields["label"],
        conf_text=fields["conf"],
        conf=float(fields["conf"]),
        x=number("x"),
        y=number("y"),
        w=number("w"),
        h=number("h"),
        order=order,
    )


def parse_detections(text: str) -> list[Detection]:
    detections: list[Detection] = []
    for order, line in enumerate(ANSI_RE.sub("", text).splitlines()):
        match = OLD_RE.match(line) or NEW_RE.match(line)
        if match:
            detections.append(detection_from_fields(match.groupdict(), order))
    return detections


def resolve_image(raw: str, dataset_dir: Path) -> Path:
    path = Path(raw)
    if path.is_absolute() and path.exists():
        return path
    if not path.is_absolute():
        candidate = dataset_dir / path
        if candidate.exists():
            return candidate
    prefix = "/content/darknet_data/"
    if raw.startswith(prefix):
        candidate = dataset_dir / raw[len(prefix) :]
        if candidate.exists():
            return candidate
    return path


def box_iou(a: Detection, b: Detection) -> float:
    if None in (a.x, a.y, a.w, a.h, b.x, b.y, b.w, b.h):
        return 0.0
    ax, ay, aw, ah = a.x, a.y, a.w, a.h
    bx, by, bw, bh = b.x, b.y, b.w, b.h
    inter_w = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    inter_h = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    intersection = inter_w * inter_h
    union = aw * ah + bw * bh - intersection
    return intersection / union if union > 0 else 0.0


def deduplicate_boxes(detections: list[Detection], iou_threshold: float = 0.5) -> list[Detection]:
    kept: list[Detection] = []
    for detection in sorted(detections, key=lambda item: item.conf, reverse=True):
        if any(box_iou(detection, other) > iou_threshold for other in kept):
            continue
        kept.append(detection)
    return kept


def raw_string(detections: list[Detection]) -> str:
    ordered = sorted(detections, key=lambda item: (item.x if item.x is not None else item.order))
    return "".join(item.label for item in ordered)


def current_string(detections: list[Detection]) -> str:
    """Emulate solver/ocr.js: drop I, then trim to 6 with its string-comparison bug."""
    kept = [item for item in detections if item.label != "I"]
    while len(kept) > 6:
        position = -1
        smallest: object = 100.0
        for index, item in enumerate(kept):
            if isinstance(smallest, float):
                worse = smallest > item.conf  # first JS comparison coerces the string to number
            else:
                worse = smallest > item.conf_text  # subsequent comparisons are lexicographic
            if worse:
                position = index
                smallest = item.conf_text
        kept.pop(position if position >= 0 else len(kept) - 1)
    return "".join(item.label for item in kept)


def fixed_string(detections: list[Detection]) -> str:
    """Deduplicate by box overlap, then keep the 6 leftmost characters."""
    if not detections:
        return ""
    has_boxes = all(item.x is not None and item.y is not None and item.w is not None and item.h is not None for item in detections)
    if has_boxes:
        kept = deduplicate_boxes(detections)
    else:
        kept = sorted(detections, key=lambda item: item.conf, reverse=True)[:6]
    kept.sort(key=lambda item: (item.x if item.x is not None else item.order))
    return "".join(item.label for item in kept[:6])


MODES = {
    "raw": raw_string,
    "current": current_string,
    "fixed": fixed_string,
}


def ensure_header(path: Path, header: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.stat().st_size == 0:
        with path.open("w", newline="") as handle:
            csv.writer(handle).writerow(header)


def run_detector(args: argparse.Namespace, image: Path) -> str:
    command = [
        str(args.darknet_bin),
        "detector",
        "test",
        "-dont_show",
        "-ext_output",
        str(args.data),
        str(args.cfg),
        str(args.weights),
        str(image),
    ]
    result = subprocess.run(
        command,
        cwd=str(args.workdir),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Darknet failed on {image}:\n{result.stdout[-2000:]}")
    return result.stdout


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--darknet-bin", required=True, type=Path)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--cfg", required=True, type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--val", required=True, type=Path)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--postproc", default="raw,current,fixed")
    parser.add_argument("--limit", type=int, default=0, help="Evaluate only the first N images; 0 means all.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    modes = [mode.strip() for mode in args.postproc.split(",") if mode.strip()]
    unknown = [mode for mode in modes if mode not in MODES]
    if unknown:
        print(f"Unknown post-processing mode(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    args.workdir.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    val_lines = [line.strip() for line in args.val.read_text().splitlines() if line.strip()]
    if args.limit > 0:
        val_lines = val_lines[: args.limit]

    summary_path = args.out_dir / "summary.csv"
    per_image_path = args.out_dir / "per_image.csv"
    ensure_header(summary_path, ["weights", "mode", "correct", "total", "accuracy"])
    ensure_header(
        per_image_path,
        ["weights", "image", "expected", "mode", "predicted", "correct", "detections"],
    )

    counts = {mode: [0, 0] for mode in modes}
    weights_name = args.weights.name

    with summary_path.open("a", newline="") as summary_handle, per_image_path.open("a", newline="") as per_image_handle:
        summary_writer = csv.writer(summary_handle)
        per_image_writer = csv.writer(per_image_handle)

        for index, raw_image in enumerate(val_lines, 1):
            image = resolve_image(raw_image, args.dataset_dir)
            if not image.exists():
                print(f"Missing validation image: {raw_image}", file=sys.stderr)
                return 1

            detections = parse_detections(run_detector(args, image))
            expected = image.stem

            for mode in modes:
                predicted = MODES[mode](detections)
                correct = predicted == expected
                counts[mode][0] += int(correct)
                counts[mode][1] += 1
                per_image_writer.writerow(
                    [
                        weights_name,
                        image.name,
                        expected,
                        mode,
                        predicted,
                        int(correct),
                        len(detections),
                    ]
                )

            if index % 20 == 0 or index == len(val_lines):
                print(f"{weights_name}: {index}/{len(val_lines)} images", flush=True)

        for mode in modes:
            correct, total = counts[mode]
            accuracy = correct / total if total else 0.0
            summary_writer.writerow([weights_name, mode, correct, total, f"{accuracy:.4f}"])
            print(f"{weights_name} [{mode}]: {correct}/{total} = {accuracy:.2%}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
