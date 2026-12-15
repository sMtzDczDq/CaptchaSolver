#!/usr/bin/env bash
# Linux wrapper. Set DARKNET_BIN, DATASET_DIR, and WEIGHTS_DIR before running.
set -euo pipefail

: "${DARKNET_BIN:?Set DARKNET_BIN to the Linux Darknet executable}"
: "${DATASET_DIR:?Set DATASET_DIR to the dataset directory}"
: "${WEIGHTS_DIR:?Set WEIGHTS_DIR to the directory containing the .weights checkpoints}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${OUT_DIR:-$PWD/reports/captcha-eval}"

exec "$SCRIPT_DIR/run_eval.sh" \
    --darknet-bin "$DARKNET_BIN" \
    --dataset-dir "$DATASET_DIR" \
    --weights-dir "$WEIGHTS_DIR" \
    --out-dir "$OUT_DIR" \
    "$@"
