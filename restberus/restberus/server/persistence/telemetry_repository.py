"""Repository for telemetry snapshot persistence operations."""

import logging

from restberus.server.persistence.database import DatabaseManager
from restberus.server.telemetry.telemetry import (
    CodeCoverageSample,
    Trace,
    TraceSpan,
    TrafficEntry,
)

logger = logging.getLogger(__name__)


def _chunk_ids(run_ids: list[str], size: int = 500) -> list[list[str]]:
    """Split run ids into chunks to stay under SQLite's bind-variable limit."""
    return [run_ids[i : i + size] for i in range(0, len(run_ids), size)]


class TelemetryRepository:
    """Data access layer for telemetry snapshots in the SQLite database."""

    def __init__(self, database_manager: DatabaseManager) -> None:
        """Initialize the telemetry repository.

        Args:
            database_manager: The database manager providing connections.
        """
        self._db = database_manager

    async def _execute_many_with_logging(self, query: str, data: list[tuple]) -> None:
        """Helper method to execute many statements with logging of expected vs actual changes.

        Args:
            query: The SQL query to execute.
            data: The list of parameter tuples to execute with the query.
        """
        query = query.strip().replace("\n", " ")
        async with self._db.transaction(create_new=True) as conn:
            await conn.executemany(query, data)

    async def save_traffic_entries(self, run_id: str, entries: list[TrafficEntry]) -> None:
        """Bulk insert traffic entries for a run.

        Args:
            run_id: The run ID associated with the entries.
            entries: List of TrafficEntry objects to persist.
        """
        if not entries:
            return
        data = [
            (
                run_id,
                entry.service_name,
                entry.timestamp,
                entry.method,
                entry.path,
                entry.status,
                entry.request_id,
                entry.res_body,
            )
            for entry in entries
        ]

        await self._execute_many_with_logging(
            """
            INSERT OR IGNORE INTO traffic_entries (run_id, service_name, timestamp, method, path, status, request_id, res_body)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            data,
        )
        logger.debug("Saved %d traffic entries", len(entries))

    async def save_coverage_samples(self, run_id: str, samples: list[CodeCoverageSample]) -> None:
        """Bulk insert code coverage samples for a run.

        Args:
            run_id: The run ID associated with the samples.
            samples: List of CodeCoverageMetrics objects to persist.
        """
        if not samples:
            return

        data = [
            (
                run_id,
                sample.timestamp,
                sample.covered_branches,
                sample.missed_branches,
                sample.covered_lines,
                sample.missed_lines,
                sample.covered_methods,
                sample.missed_methods,
                sample.service_name,
            )
            for sample in samples
        ]

        await self._execute_many_with_logging(
            """
                INSERT INTO coverage_samples (
                run_id, timestamp, covered_branches, missed_branches, covered_lines,
                missed_lines, covered_methods, missed_methods, service_name
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
            data,
        )
        logger.debug("Saved %d coverage samples", len(samples))

    async def get_traffic_entries_for_run(
        self, run_id: str, head: int | None = None
    ) -> list[TrafficEntry]:
        """Retrieve all traffic entries for a run, ordered by timestamp.

        Args:
            run_id: The unique run identifier.
            head: The maximum number of entries to retrieve.

        Returns:
            A list of TrafficEntry objects.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT * FROM traffic_entries WHERE run_id = ? ORDER BY timestamp ASC"
                + (" LIMIT ?" if head is not None else ""),
                (run_id, head) if head is not None else (run_id,),
            )
            rows = await cursor.fetchall()
        return [TrafficEntry.model_validate(dict(row)) for row in rows]

    async def count_traffic_entries_for_run(self, run_id: str) -> int:
        """Count the number of traffic entries for a run.

        Args:
            run_id: The unique run identifier.

        Returns:
            The count of traffic entries.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT COUNT(*) as count FROM traffic_entries WHERE run_id = ?",
                (run_id,),
            )
            row = await cursor.fetchone()
        if row is None:
            raise ValueError(f"Failed to count traffic entries for run_id={run_id}")
        return row["count"]

    async def get_traffic_time_span_for_run(self, run_id: str) -> float | None:
        """Calculate the time span in seconds between the first and last traffic entry for a run.

        Args:
            run_id: The unique run identifier.

        Returns:
            The time span in (fractional) seconds, or None if there are fewer than 2 entries.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT MIN(timestamp) as min_timestamp, MAX(timestamp) as max_timestamp FROM traffic_entries WHERE run_id = ?",
                (run_id,),
            )
            row = await cursor.fetchone()

        if row is None or row["min_timestamp"] is None or row["max_timestamp"] is None:
            return None

        return row["max_timestamp"] - row["min_timestamp"]

    async def get_coverage_samples_for_run(self, run_id: str) -> list[CodeCoverageSample]:
        """Retrieve all coverage samples for a run, ordered by timestamp.

        Args:
            run_id: The unique run identifier.

        Returns:
            A list of CodeCoverageMetrics objects.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT * FROM coverage_samples WHERE run_id = ? ORDER BY timestamp ASC",
                (run_id,),
            )
            rows = await cursor.fetchall()
        return [CodeCoverageSample.model_validate(dict(row)) for row in rows]

    async def count_coverage_samples_for_run_and_service(self, run_id: str) -> dict[str, int]:
        """Count the number of coverage samples for a run and service.

        Args:
            run_id: The unique run identifier.

        Returns:
            A dictionary mapping service names to their respective count of coverage samples.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT service_name, COUNT(*) as count FROM coverage_samples WHERE run_id = ? GROUP BY service_name",
                (run_id,),
            )
            rows = await cursor.fetchall()
        return {row["service_name"]: row["count"] for row in rows}

    async def count_traffic_for_runs(
        self, run_ids: list[str]
    ) -> dict[str, tuple[int, float | None]]:
        """Count traffic entries and compute time spans for several runs.

        Args:
            run_ids: The run identifiers to look up.

        Returns:
            A mapping of run_id to a ``(traffic_count, time_span)`` pair. The time span
            is in (fractional) seconds, or None when the run has fewer than two entries.
            Runs without traffic entries are omitted.
        """
        results: dict[str, tuple[int, float | None]] = {}
        async with self._db.connection(create_new=True) as connection:
            for chunk in _chunk_ids(run_ids):
                placeholders = ", ".join("?" for _ in chunk)
                cursor = await connection.execute(
                    "SELECT run_id, COUNT(*) AS count, MIN(timestamp) AS min_timestamp, "
                    "MAX(timestamp) AS max_timestamp "
                    f"FROM traffic_entries WHERE run_id IN ({placeholders}) GROUP BY run_id",
                    chunk,
                )
                rows = await cursor.fetchall()
                for row in rows:
                    span = (
                        row["max_timestamp"] - row["min_timestamp"]
                        if row["min_timestamp"] is not None
                        else None
                    )
                    results[row["run_id"]] = (row["count"], span)
        return results

    async def count_coverage_samples_for_runs_and_services(
        self, run_ids: list[str]
    ) -> dict[str, dict[str, int]]:
        """Count coverage samples per service for several runs.

        Args:
            run_ids: The run identifiers to look up.

        Returns:
            A mapping of run_id to a mapping of service_name to sample count. Runs
            without coverage samples are omitted.
        """
        results: dict[str, dict[str, int]] = {}
        async with self._db.connection(create_new=True) as connection:
            for chunk in _chunk_ids(run_ids):
                placeholders = ", ".join("?" for _ in chunk)
                cursor = await connection.execute(
                    "SELECT run_id, service_name, COUNT(*) AS count "
                    f"FROM coverage_samples WHERE run_id IN ({placeholders}) "
                    "GROUP BY run_id, service_name",
                    chunk,
                )
                rows = await cursor.fetchall()
                for row in rows:
                    results.setdefault(row["run_id"], {})[row["service_name"]] = row["count"]
        return results

    async def save_trace_spans(self, run_id: str, spans: list[TraceSpan]) -> None:
        """Bulk insert trace spans for a run.

        Args:
            run_id: The run ID associated with the spans.
            spans: List of TraceSpan objects to persist.
        """
        if not spans:
            return

        data = [
            (
                run_id,
                span.trace_id,
                span.span_id,
                span.request_id,
                span.parent_span_id,
                span.service_name,
                span.kind,
                span.status_code,
                span.method,
                span.path,
                span.start_time_us,
                span.duration_us,
                span.peer_ip,
            )
            for span in spans
        ]

        await self._execute_many_with_logging(
            """
                INSERT OR IGNORE INTO trace_spans (run_id, trace_id, span_id, request_id, parent_span_id, service_name, kind, status_code, method, path, start_time_us, duration_us, peer_ip)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
            data,
        )
        logger.debug("Saved %d trace spans", len(spans))

    async def get_trace_spans_for_run(self, run_id: str) -> list[TraceSpan]:
        """Retrieve all trace spans for a run, ordered by start time.

        Args:
            run_id: The unique run identifier.

        Returns:
            A list of TraceSpan objects.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT * FROM trace_spans WHERE run_id = ? ORDER BY start_time_us ASC",
                (run_id,),
            )
            rows = await cursor.fetchall()
        return [TraceSpan.model_validate(dict(row)) for row in rows]

    async def get_traces_for_run(self, run_id: str) -> list[Trace]:
        """Retrieve all traces (grouped spans) for a run.

        Args:
            run_id: The unique run identifier.

        Returns:
            A list of Trace objects.
        """
        spans = await self.get_trace_spans_for_run(run_id)

        traces_map: dict[str, list[TraceSpan]] = {}
        for span in spans:
            traces_map.setdefault(span.trace_id, []).append(span)

        return [
            Trace(trace_id=trace_id, spans=sorted(trace_spans, key=lambda s: s.start_time_us))
            for trace_id, trace_spans in traces_map.items()
        ]

    async def count_trace_spans_for_run(self, run_id: str) -> int:
        """Count trace spans for a run.

        Args:
            run_id: The unique run identifier.

        Returns:
            The count of trace spans.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT COUNT(*) as count FROM trace_spans WHERE run_id = ?",
                (run_id,),
            )
            row = await cursor.fetchone()
        if row is None:
            raise ValueError(f"Failed to count trace spans for run_id={run_id}")
        return row["count"]
