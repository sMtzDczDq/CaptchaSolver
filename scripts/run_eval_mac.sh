#!/usr/bin/env bash
# macOS wrapper with the local built Darknet and dataset paths.
set -xeuo pipefail

#export TMPDIR="/private/var/folders/tf/tft48txs52v_t34qrht08xnh0000gn/T/opencode"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec "$SCRIPT_DIR/run_eval.sh" \
    --darknet-bin /Users/mitch/projects/captchaSolver/darknet/build-macos/src-cli/darknet \
    --dataset-dir /Users/mitch/projects/CaptchaSolver/yolo/dataset \
    --weights-dir /Users/mitch/projects/CaptchaSolver/yolo2 \
    --out-dir /Users/mitch/projects/CaptchaSolver/reports/captcha-eval \
    "$@"
