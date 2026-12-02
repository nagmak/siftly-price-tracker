"""Siftly runtime: fetches, stores and judges prices."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("siftly-price-tracker")
except PackageNotFoundError:  # running from source without `uv sync`
    __version__ = "0.0.0+unknown"
