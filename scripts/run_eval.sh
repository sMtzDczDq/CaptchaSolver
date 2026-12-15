#!/usr/bin/env bash
# Portable captcha evaluator runner for Linux and macOS.
set -xeuo pipefail

usage() {
    cat <<'EOF'
Usage: run_eval.sh --darknet-bin BIN --dataset-dir DIR --weights-dir DIR [options]

Required:
  --darknet-bin PATH   Darknet executable
  --dataset-dir PATH   Directory containing obj.data, obj.names, train.txt,
                       val.txt, and yolov4-tiny-custom.cfg
  --weights-dir PATH   Directory containing yolov4-tiny-custom_*.weights

Options:
  --out-dir PATH       Report directory (default: ./reports/captcha-eval)
  --postproc LIST      Comma-separated raw,current,fixed (default: all)
  --limit N            Evaluate only the first N validation images
  --with-map           Also run `darknet detector map` for each checkpoint
  -h, --help           Show this help
EOF
}

DARKNET_BIN=""
DATASET_DIR=""
WEIGHTS_DIR=""
OUT_DIR="./reports/captcha-eval"
POSTPROC="raw,current,fixed"
LIMIT=""
WITH_MAP=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --darknet-bin)
            DARKNET_BIN="${2:?--darknet-bin requires a path}"
            shift 2
            ;;
        --dataset-dir)
            DATASET_DIR="${2:?--dataset-dir requires a path}"
            shift 2
            ;;
        --weights-dir)
            WEIGHTS_DIR="${2:?--weights-dir requires a path}"
            shift 2
            ;;
        --out-dir)
            OUT_DIR="$2"
            shift 2
            ;;
        --postproc)
            POSTPROC="$2"
            shift 2
            ;;
        --limit)
            LIMIT="$2"
            shift 2
            ;;
        --with-map)
            WITH_MAP=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [[ -z "$DARKNET_BIN" || -z "$DATASET_DIR" || -z "$WEIGHTS_DIR" ]]; then
    echo "Missing required argument." >&2
    usage >&2
    exit 2
fi

if [[ ! -x "$DARKNET_BIN" ]]; then
    echo "Darknet binary is not executable: $DARKNET_BIN" >&2
    exit 2
fi
if [[ ! -d "$DATASET_DIR" ]]; then
    echo "Dataset directory does not exist: $DATASET_DIR" >&2
    exit 2
fi
if [[ ! -d "$WEIGHTS_DIR" ]]; then
    echo "Weights directory does not exist: $WEIGHTS_DIR" >&2
    exit 2
fi

for required in obj.data obj.names train.txt val.txt yolov4-tiny-custom.cfg; do
    if [[ ! -f "$DATASET_DIR/$required" ]]; then
        echo "Missing dataset file: $DATASET_DIR/$required" >&2
        exit 2
    fi
done

DARKNET_BIN="$(cd "$(dirname "$DARKNET_BIN")" && pwd)/$(basename "$DARKNET_BIN")"
DATASET_DIR="$(cd "$DATASET_DIR" && pwd)"
WEIGHTS_DIR="$(cd "$WEIGHTS_DIR" && pwd)"
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/captcha-eval.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

mkdir -p "$WORK/backup"
cp "$DATASET_DIR/obj.names" "$WORK/obj.names"
# Inference does not need the training batch size; a single image avoids GPU/ROCm workspace OOM.
sed -e 's/^[[:space:]]*batch[[:space:]]*=.*/batch=1/' \
    -e 's/^[[:space:]]*subdivisions[[:space:]]*=.*/subdivisions=1/' \
    "$DATASET_DIR/yolov4-tiny-custom.cfg" > "$WORK/yolov4-tiny-custom.cfg"
sed "s#/content/darknet_data#$DATASET_DIR#g" "$DATASET_DIR/train.txt" > "$WORK/train.txt"
sed "s#/content/darknet_data#$DATASET_DIR#g" "$DATASET_DIR/val.txt" > "$WORK/val.txt"

classes="$(awk 'END {print NR}' "$WORK/obj.names")"
cat > "$WORK/obj.data" <<EOF
classes = $classes
train = $WORK/train.txt
valid = $WORK/val.txt
names = $WORK/obj.names
backup = $WORK/backup
EOF

shopt -s nullglob
weights=()
while IFS= read -r weight; do
    weights+=("$weight")
done < <(printf '%s\n' "$WEIGHTS_DIR"/yolov4-tiny-custom_*.weights | sort)

if [[ ${#weights[@]} -eq 0 ]]; then
    echo "No yolov4-tiny-custom_*.weights found in $WEIGHTS_DIR" >&2
    exit 2
fi

echo "Evaluating ${#weights[@]} checkpoints from $WEIGHTS_DIR"
echo "Reports: $OUT_DIR"

for weight in "${weights[@]}"; do
    name="$(basename "$weight" .weights)"

    if (( WITH_MAP )); then
        echo "mAP: $name"
        (
            cd "$WORK"
            "$DARKNET_BIN" detector map "$WORK/obj.data" "$WORK/yolov4-tiny-custom.cfg" "$weight" 2>&1
        ) | tee "$OUT_DIR/$name.map.txt"
    fi

    extra=()
    if [[ -n "$LIMIT" ]]; then
        extra+=(--limit "$LIMIT")
    fi

    echo "Exact accuracy: $name"
    python3 "$SCRIPT_DIR/eval_captcha.py" \
        --darknet-bin "$DARKNET_BIN" \
        --data "$WORK/obj.data" \
        --cfg "$WORK/yolov4-tiny-custom.cfg" \
        --weights "$weight" \
        --val "$WORK/val.txt" \
        --dataset-dir "$DATASET_DIR" \
        --out-dir "$OUT_DIR" \
        --workdir "$WORK" \
        --postproc "$POSTPROC" \
        "${extra[@]}"
done

echo "Done. Summary: $OUT_DIR/summary.csv"
