#!/bin/bash
set -u
root=$(cd "$(dirname "$0")" && pwd)
failed=0
for suite in "$root"/*-tests/run.sh; do
    name=$(basename "$(dirname "$suite")")
    echo "Running $name"
    if ! bash "$suite"; then
        echo "$name failed" >&2
        failed=1
    fi
done
exit "$failed"
