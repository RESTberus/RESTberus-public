"""Unified fault bucket store."""

from restberus.server.telemetry.faults.body_signature import jaccard_similarity
from restberus.server.telemetry.faults.model import FaultBucket, FaultSignature, TracePath

__all__ = ["FaultStore"]


def _paths_compatible(path1: TracePath | None, path2: TracePath | None) -> bool:
    """Whether two trace paths are compatible for bucket merging.

    Compatibility means one path's element set is a subset of the other's,
    allowing partial traces (missing spans) to merge with full traces.
    When either path is ``None`` (no trace data available) they are always
    compatible, falling through to body-Jaccard. Visible faults are only compared
    within the same partition (traced or untraced), so a ``None`` path here comes
    from two untraced faults.
    """
    set1 = set(path1) if path1 else set()
    set2 = set(path2) if path2 else set()
    if not set1 or not set2:
        return True
    return set1.issubset(set2) or set2.issubset(set1)


def _same_traced_origin(sig: FaultSignature, other: FaultSignature) -> bool:
    """Whether two faults fail in the same traced 5XX origin service."""
    return (
        sig.traced
        and other.traced
        and sig.origin.service == other.origin.service
        and (500 <= sig.origin.status < 600)
        and (500 <= other.origin.status < 600)
    )


class FaultStore:
    """Insertion-ordered bucket list with one merge policy for all fault kinds."""

    def __init__(
        self,
        threshold: float,
        target: str,
    ) -> None:
        self.threshold = threshold
        self.target = target
        self.buckets: list[FaultBucket] = []

    def _is_compatible_target_origin(self, sig: FaultSignature, ref: FaultSignature) -> bool:
        return sig.origin.service != self.target or sig.origin.operation == ref.origin.operation

    def _matches_hidden(self, sig: FaultSignature, ref: FaultSignature) -> bool:
        if sig.origin == ref.origin and _paths_compatible(sig.trace_path, ref.trace_path):
            return True
        return _same_traced_origin(sig, ref) and self._is_compatible_target_origin(sig, ref)

    def _find_bucket(self, sig: FaultSignature) -> FaultBucket | None:
        best: FaultBucket | None = None
        best_sim = 0.0
        for bucket in self.buckets:
            ref = bucket.signature
            if (sig.body_words is None) != (ref.body_words is None):
                if _same_traced_origin(sig, ref) and self._is_compatible_target_origin(sig, ref):
                    return bucket
                continue
            if sig.body_words is None:
                if self._matches_hidden(sig, ref):
                    return bucket
                continue
            # A traced and an untraced visible fault never share a bucket: an untraced
            # bucket would otherwise absorb traced faults with incompatible paths.
            if (sig.trace_path is None) != (ref.trace_path is None):
                continue
            skip_trace_gate = _same_traced_origin(sig, ref) and sig.origin.service != self.target
            if not skip_trace_gate and not _paths_compatible(sig.trace_path, ref.trace_path):
                continue
            assert sig.body_words is not None and ref.body_words is not None
            sim = jaccard_similarity(sig.body_words, ref.body_words)
            if sim >= self.threshold and sim > best_sim:
                best, best_sim = bucket, sim
        return best

    def add(self, sig: FaultSignature, observed_status: int) -> None:
        """Merge an observation into an existing bucket or create a new one."""
        is_visible = sig.body_words is not None
        best = self._find_bucket(sig)
        if best is None:
            best = FaultBucket(
                signature=sig,
                statuses=set(),
                origins=set(),
                count=0,
                has_visible=is_visible,
            )
            self.buckets.append(best)
        else:
            if is_visible:
                best.has_visible = True
                if best.signature.body_words is None:
                    best.signature = sig
        best.statuses.add(observed_status)
        best.origins.add(sig.origin)
        best.count += 1

    def unique_faults_5xx(self) -> int:
        """Total unique fault buckets."""
        return len(self.buckets)

    def downstream_unique_faults_5xx(self) -> int:
        """Buckets whose origin includes a non-target service."""
        return sum(1 for b in self.buckets if any(o.service != self.target for o in b.origins))

    def target_unique_faults_5xx(self) -> int:
        """Buckets whose origin includes the target service."""
        return sum(1 for b in self.buckets if any(o.service == self.target for o in b.origins))

    def hidden_unique_faults_5xx(self) -> int:
        """Buckets containing only hidden faults (no visible observations)."""
        return sum(1 for b in self.buckets if not b.has_visible)
