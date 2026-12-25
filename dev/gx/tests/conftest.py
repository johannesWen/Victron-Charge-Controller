"""Run the transport package in isolation, without importing Home Assistant."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "custom_components/victron_charge_control"))
