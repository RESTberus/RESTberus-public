#!/bin/sh
set -e

cd /tool

while true; do
    python3 entrypoint.py /app/spec.json "$TARGET_URL" "$TIME_BUDGET_SECONDS"

    if [ -n "${RANDOM_SEED}" ]; then
        # increment random seed for next retry to avoid same sequence
        RANDOM_SEED=$((RANDOM_SEED + 1))
        export RANDOM_SEED
    fi
done
