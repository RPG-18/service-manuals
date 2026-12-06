"""Read-only, per-attempt pipeline timing observations.

Missing clocks stay unknown. These projections never inspect worker files or use
collection/admission as a proxy for runtime completion.
"""

from datetime import datetime
from math import isfinite


_TIMESTAMP_FIELDS = (
    'ready_at', 'claimed_at', 'worker_completed_at', 'first_collect_at',
    'validated_at', 'accepted_at', 'admitted_at', 'retry_not_before', 'retry_delay_recorded_at',
)
_INTERVALS = {
    'ready_to_claimed_seconds': ('created_at', 'claimed_at'),
    'claimed_to_accepted_seconds': ('claimed_at', 'accepted_at'),
    'readiness_to_claim_seconds': ('ready_at', 'claimed_at'),
    'claim_to_worker_completion_seconds': ('claimed_at', 'worker_completed_at'),
    'worker_completion_to_first_collect_seconds': ('worker_completed_at', 'first_collect_at'),
    'first_collect_to_validated_seconds': ('first_collect_at', 'validated_at'),
    'validated_to_acceptance_seconds': ('validated_at', 'accepted_at'),
    'validated_to_admission_seconds': ('validated_at', 'admitted_at'),
    'predecessor_acceptance_to_claim_seconds': ('predecessor_accepted_at', 'claimed_at'),
    'provider_delay_seconds': ('retry_delay_recorded_at', 'retry_not_before'),
}


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            return None
        return parsed
    except (ValueError, OverflowError):
        return None


def _seconds(start, end):
    if start is None or end is None:
        return None
    try:
        seconds = (end - start).total_seconds()
    except (ValueError, OverflowError):
        return None
    return seconds if isfinite(seconds) and seconds >= 0 else None


def timings(state):
    """Return independent clock intervals for every stored attempt, in order.

    A predecessor contributes only its current succeeded attempt's acceptance;
    historical attempts and transitive predecessor links are not substitutes.
    Job readiness/provider fields are deliberately not fallback attempt clocks.
    """
    jobs = state.get('jobs', [])
    by_id = {job['id']: job for job in jobs}
    rows = []
    for job in jobs:
        predecessor = by_id.get(job.get('predecessor'))
        predecessor_accepted_at = None
        if predecessor is not None and predecessor.get('state') == 'succeeded':
            previous_attempts = predecessor.get('attempts', [])
            if previous_attempts:
                predecessor_accepted_at = previous_attempts[-1].get('accepted_at')
        for attempt in job.get('attempts', []):
            clocks = {key: _timestamp(attempt.get(key)) for key in _TIMESTAMP_FIELDS}
            clocks['created_at'] = _timestamp(job.get('created_at'))
            clocks['predecessor_accepted_at'] = _timestamp(predecessor_accepted_at)
            row = {'job': job['id'], 'attempt': attempt['number']}
            row.update({key: attempt.get(key) if clocks[key] is not None else None
                        for key in _TIMESTAMP_FIELDS})
            row.update({key: _seconds(clocks[start], clocks[end])
                        for key, (start, end) in _INTERVALS.items()})
            rows.append(row)
    return rows


def statistics(rows):
    """List finite nonnegative observations and counts, without percentiles."""
    result = {key: {'count': 0, 'values': []} for key in _INTERVALS}
    for row in rows:
        for key, summary in result.items():
            value = row.get(key)
            if type(value) not in (int, float):
                continue
            try:
                valid = isfinite(value) and value >= 0
            except OverflowError:
                valid = False
            if valid:
                summary['values'].append(value)
                summary['count'] += 1
    return result
