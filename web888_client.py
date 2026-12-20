"""Web-888 client for the Docker/MQTT bridge.

The client lives in one place: custom_components/web888/web888_client.py,
shared with the Home Assistant integration. This file loads that module by
path so `from web888_client import ...` works when the bridge is run from a
checkout. The Docker image copies the shared file here directly.
"""
import importlib.util
import pathlib
import sys

_path = pathlib.Path(__file__).resolve().parent / "custom_components" / "web888" / "web888_client.py"
_spec = importlib.util.spec_from_file_location(__name__, _path)
_module = importlib.util.module_from_spec(_spec)
sys.modules[__name__] = _module
_spec.loader.exec_module(_module)
