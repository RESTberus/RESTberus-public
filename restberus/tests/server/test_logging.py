import logging
from typing import Any

from restberus.server.logging import ContextFilter, bind


def test_context_filter_propagation():
    """Verify ContextFilter injects bound context variables into log records."""
    ctx_filter = ContextFilter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=10,
        msg="Hello World",
        args=(),
        exc_info=None,
    )
    rec: Any = record

    # Before binding
    ctx_filter.filter(record)
    assert rec.experiment_id == ""
    assert rec.run_id == ""
    assert rec._ctx == ""

    # After binding experiment_id
    with bind(experiment_id="exp-123"):
        ctx_filter.filter(record)
        assert rec.experiment_id == "exp-123"
        assert rec.run_id == ""
        assert rec._ctx == " [exp=exp-123]"

    # After binding both
    with bind(experiment_id="exp-123", run_id="run-456"):
        ctx_filter.filter(record)
        assert rec.experiment_id == "exp-123"
        assert rec.run_id == "run-456"
        assert rec._ctx == " [exp=exp-123][run=run-456]"

    # After block exits, context should reset
    ctx_filter.filter(record)
    assert rec.experiment_id == ""
    assert rec.run_id == ""
    assert rec._ctx == ""
