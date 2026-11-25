#!/bin/sh
# Idempotent seed on every start: creates the schema, adds demo customers/products only when the tables are empty,
# and adds the commercial policies + vector index only when none exist. Existing data in /data is never overwritten.
set -e
python -m scripts.seed
exec "$@"
