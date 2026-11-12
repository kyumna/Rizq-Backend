#!/bin/sh
set -e

export PYTHONPATH=$(pwd)

echo "Waiting for the database..."
python app/backend_pre_start.py

echo "Running migrations..."
alembic upgrade head

echo "Pre-start finished"
