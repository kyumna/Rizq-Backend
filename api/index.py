"""Vercel entrypoint. Vercel runs the ASGI object named `app` as a serverless function;
vercel.json rewrites every path to it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app  # noqa: E402,F401
