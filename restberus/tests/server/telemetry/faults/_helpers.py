"""Shared entry and span builders for FaultAnalyzer tests."""

from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry


def _entry(status, body, service_name="svc", method="GET", path="/"):
    return TrafficEntry(
        service_name=service_name,
        timestamp=0.0,
        method=method,
        path=path,
        status=status,
        request_id="",
        res_body=body,
    )


def _span(service, path, *, start=0, status=None, parent=None, span_id="", duration=0):
    return TraceSpan(
        trace_id="t",
        span_id=span_id,
        request_id="",
        service_name=service,
        status_code=status,
        method="GET",
        path=path,
        start_time_us=start,
        duration_us=duration,
        parent_span_id=parent,
    )
