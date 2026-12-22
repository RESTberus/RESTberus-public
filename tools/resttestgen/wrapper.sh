#!/bin/sh
set -e
mkdir -p /tool/apis/experiment-api/specifications/
cp /app/spec.json /tool/apis/experiment-api/specifications/

# Build base api-config.yml
cat <<EOF > /tool/apis/experiment-api/api-config.yml
specificationFileName: spec.json
host: $TARGET_URL
EOF

# Ensure RestTestGen uses the correct API
cat <<EOF > /tool/rtg-config.yml
apiUnderTest: experiment-api
strategyClassName: NominalAndErrorStrategy
EOF

# Place dictionary where RestTestGen's LlmParameterValueProvider expects it:
# apis/<api>/dictionaries/llm.json
if [ -f /app/dictionary.json ]; then
    mkdir -p /tool/apis/experiment-api/dictionaries/
    cp /app/dictionary.json /tool/apis/experiment-api/dictionaries/llm.json
fi

cd /tool

while true; do
    java -jar /tool/resttestgen.jar -a experiment-api 

    if [ -n "${RANDOM_SEED}" ]; then
        # increment random seed for next retry to avoid same sequence
        RANDOM_SEED=$((RANDOM_SEED + 1))
        export RANDOM_SEED
    fi
done
