"""Regression tests for the market body preprocessor fix.

The old ``_preprocess_market`` used ``.get("message", "")`` which collapsed
any JSON body without a ``"message"`` key into ``{"500"}`` tokens. The fix
uses ``["message"]`` so missing keys raise ``KeyError`` and the body passes
through unchanged — matching RESTgym's behavior.
"""

from restberus.server.telemetry.faults import FaultAnalyzer
from tests.server.telemetry.faults._helpers import _entry


def test_missing_message_key_keeps_body():
    """Two distinct JSON bodies without "message" must form separate buckets."""
    analyzer = FaultAnalyzer("market")
    analyzer.add_entry(_entry(500, '{"error": "NullPointerException"}'))
    analyzer.add_entry(_entry(500, '{"error": "ConnectionRefused"}'))
    assert analyzer.get_unique_faults_5xx() == 2


def test_message_extracted():
    """A JSON body with "message" still extracts it."""
    analyzer = FaultAnalyzer("market")
    analyzer.add_entry(_entry(500, '{"message": "out of memory [pool=main]"}'))
    analyzer.add_entry(_entry(500, '{"message": "out of memory [pool=worker]"}'))
    # bracket content stripped -> both become "out of memory" -> 1 bucket
    assert analyzer.get_unique_faults_5xx() == 1


def test_non_json_passthrough():
    """Non-JSON bodies pass through the preprocessor unchanged."""
    analyzer = FaultAnalyzer("market")
    analyzer.add_entry(_entry(500, "plain text error"))
    analyzer.add_entry(_entry(500, "different plain text"))
    assert analyzer.get_unique_faults_5xx() == 2


def test_non_string_message_keeps_body():
    """A non-string "message" value (e.g. number) keeps the raw body."""
    analyzer = FaultAnalyzer("market")
    analyzer.add_entry(_entry(500, '{"message": 42}'))
    analyzer.add_entry(_entry(500, '{"message": 99}'))
    assert analyzer.get_unique_faults_5xx() == 2
