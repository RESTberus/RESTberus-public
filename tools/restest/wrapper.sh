#!/bin/sh
set -e

cd /tool

# Stage the OAS and let restest-cli generate RESTest's test configuration.
bash ./config.sh

while true; do
    # RANDOM_SEED is read by RESTestRandom in the patched restest-cli.jar
    # (see test-tools/restest/README.md).
    bash ./run.sh || true

    if [ -n "${RANDOM_SEED}" ]; then
        # increment random seed for next retry to avoid same sequence
        RANDOM_SEED=$((RANDOM_SEED + 1))
        export RANDOM_SEED
    fi
done
