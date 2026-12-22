#!/bin/sh
set -e

# Schemathesis 4.x renamed the 3.x flags: --url, --seed, --max-examples, and
# --request-timeout is in seconds (it was milliseconds in 3.x). --seed also reads
# RANDOM_SEED on its own, but it is passed explicitly so the per-retry increment below
# is the value actually used.
while true; do
    if [ -n "${RANDOM_SEED}" ]; then
        schemathesis run \
            --url "$TARGET_URL" \
            --checks all \
            --no-color \
            --continue-on-failure \
            --seed "$RANDOM_SEED" \
            --max-examples 100000 \
            --request-timeout 4 \
            --workers 4 \
            /app/spec.json || true
        # increment random seed for next retry to avoid same sequence
        RANDOM_SEED=$((RANDOM_SEED + 1))
        export RANDOM_SEED
    else
        schemathesis run \
            --url "$TARGET_URL" \
            --checks all \
            --no-color \
            --continue-on-failure \
            --max-examples 100000 \
            --request-timeout 4 \
            --workers 4 \
            /app/spec.json || true
    fi
done
