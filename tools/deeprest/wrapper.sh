#!/bin/sh
set -e

# The image (test-tools/resttestgen/DeepREST.dockerfile) ships the jar, the Python
# agent, the j2p/p2j FIFOs and entrypoint.sh under /tool; only the API under test
# has to be staged here.
cd /tool

API_DIR=/tool/apis/experiment-api
mkdir -p "$API_DIR/specifications"
cp /app/spec.json "$API_DIR/specifications/spec.json"
cat <<EOF > "$API_DIR/api-config.yml"
specificationFileName: spec.json
host: $TARGET_URL
EOF

# LlmParameterValueProvider expects the dictionary at apis/<api>/dictionaries/llm.json
if [ -f /app/dictionary.json ]; then
    mkdir -p "$API_DIR/dictionaries"
    cp /app/dictionary.json "$API_DIR/dictionaries/llm.json"
fi

while true; do
    # entrypoint.sh starts deeprest.py, then RestTestGen with -a experiment-api
    # -s DeepRestStrategy, and returns once Java exits (killing the Python side).
    /tool/entrypoint.sh || true

    if [ -n "${RANDOM_SEED}" ]; then
        # increment random seed for next retry to avoid same sequence
        RANDOM_SEED=$((RANDOM_SEED + 1))
        export RANDOM_SEED
    fi
done
