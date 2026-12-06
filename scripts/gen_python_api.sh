#!/usr/bin/env bash
# Regenerate the Python protobuf modules from proto/. Needs .venv with grpcio-tools.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p python/editbrain_api
.venv/bin/python -m grpc_tools.protoc -Iproto \
  --python_out=python/editbrain_api --pyi_out=python/editbrain_api proto/editbrain/v1/*.proto
