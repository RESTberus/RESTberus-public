from unittest.mock import MagicMock


def _job_with_condition(cond_type, status, reason=None, message=None):
    """Build a MagicMock V1Job whose status carries a single condition.

    The condition attributes are set explicitly because a bare ``MagicMock().reason`` is a
    Mock and would never compare equal to a real string like ``"DeadlineExceeded"``.
    """
    cond = MagicMock()
    cond.type = cond_type
    cond.status = status
    cond.reason = reason
    cond.message = message
    job = MagicMock()
    job.status.conditions = [cond]
    return job
