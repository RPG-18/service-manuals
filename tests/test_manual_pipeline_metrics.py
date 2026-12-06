"""Small offline tests for pipeline timing observations."""

from copy import deepcopy
import unittest

from scripts.manual_pipeline_metrics import statistics, timings


def clock(second):
    return f'2026-12-05T00:{second // 60:02d}:{second % 60:02d}+00:00'


def job(identifier='job', **extra):
    return dict(id=identifier, created_at=clock(0), state='claimed', attempts=[], **extra)


class PipelineMetricsTest(unittest.TestCase):
    def test_exact_independent_clocks_preserve_legacy_intervals(self):
        predecessor = job('previous')
        predecessor.update(state='succeeded', attempts=[dict(number=1, accepted_at=clock(7))])
        current = job(predecessor='previous')
        current['attempts'] = [dict(number=1, ready_at=clock(10), claimed_at=clock(20),
                                    worker_completed_at=clock(35), first_collect_at=clock(41),
                                    validated_at=clock(44), accepted_at=clock(49), admitted_at=clock(51),
                                    retry_delay_recorded_at=clock(2), retry_not_before=clock(8))]
        state = {'jobs': [predecessor, current]}
        before = deepcopy(state)
        row = timings(state)[1]
        expected = {
            'ready_to_claimed_seconds': 20,
            'claimed_to_accepted_seconds': 29,
            'readiness_to_claim_seconds': 10,
            'claim_to_worker_completion_seconds': 15,
            'worker_completion_to_first_collect_seconds': 6,
            'first_collect_to_validated_seconds': 3,
            'validated_to_acceptance_seconds': 5,
            'validated_to_admission_seconds': 7,
            'predecessor_acceptance_to_claim_seconds': 13,
            'provider_delay_seconds': 6,
        }
        self.assertEqual({key: row[key] for key in expected}, expected)
        self.assertEqual(row['worker_completed_at'], clock(35))
        self.assertEqual(state, before)

    def test_legacy_has_only_known_clocks_and_no_completion_inference(self):
        current = job()
        current.update(ready_at=clock(1), retry_not_before=clock(9))
        current['attempts'] = [dict(number=1, claimed_at=clock(20), accepted_at=clock(50),
                                    finished_at=clock(30), worker_stopped=True,
                                    result_path='worker-result.json')]
        row = timings({'jobs': [current]})[0]
        self.assertEqual(row['ready_to_claimed_seconds'], 20)
        self.assertEqual(row['claimed_to_accepted_seconds'], 30)
        for key in (
            'readiness_to_claim_seconds', 'claim_to_worker_completion_seconds',
            'worker_completion_to_first_collect_seconds', 'first_collect_to_validated_seconds',
            'validated_to_admission_seconds', 'predecessor_acceptance_to_claim_seconds',
            'validated_to_acceptance_seconds', 'provider_delay_seconds',
        ):
            self.assertIsNone(row[key], key)
        self.assertIsNone(row['worker_completed_at'])
        self.assertIsNone(row['ready_at'])

    def test_receipt_acceptance_is_not_admission_without_explicit_clock(self):
        current = job()
        current['attempts'] = [
            dict(number=1, claimed_at=clock(1), validated_at=clock(3),
                 accepted_at=clock(5), outcome='incomplete', accepted_phase='en_review_ready'),
            dict(number=2, claimed_at=clock(6), validated_at=clock(8),
                 accepted_at=clock(10), outcome='verified', accepted_phase='verified'),
            dict(number=3, claimed_at=clock(11), validated_at=clock(13),
                 accepted_at=clock(15), admitted_at=clock(15),
                 outcome='source_blocked', accepted_phase='en_source_blocked'),
        ]
        rows = timings({'jobs': [current]})
        self.assertEqual([row['validated_to_acceptance_seconds'] for row in rows], [2, 2, 2])
        self.assertEqual([row['validated_to_admission_seconds'] for row in rows], [None, None, 2])
        self.assertEqual(statistics(rows)['validated_to_admission_seconds'], {'count': 1, 'values': [2]})
        for value in ('2026-12-05T00:00:15', float('nan'), clock(12)):
            current['attempts'][-1]['admitted_at'] = value
            self.assertIsNone(timings({'jobs': [current]})[-1]['validated_to_admission_seconds'])

    def test_retries_keep_attempt_readiness_and_provider_windows_separate(self):
        current = job()
        current.update(ready_at=clock(80), retry_not_before=clock(99))
        current['attempts'] = [
            dict(number=1, ready_at=clock(5), claimed_at=clock(10),
                 worker_completed_at=clock(15), retry_delay_recorded_at=clock(16),
                 retry_not_before=clock(26)),
            dict(number=2, ready_at=clock(27), claimed_at=clock(40),
                 worker_completed_at=clock(45), first_collect_at=clock(47),
                 validated_at=clock(48), accepted_at=clock(50)),
        ]
        first, second = timings({'jobs': [current]})
        self.assertEqual([first['attempt'], second['attempt']], [1, 2])
        self.assertEqual(first['readiness_to_claim_seconds'], 5)
        self.assertEqual(second['readiness_to_claim_seconds'], 13)
        self.assertEqual(first['provider_delay_seconds'], 10)
        self.assertIsNone(second['provider_delay_seconds'])
        self.assertEqual(second['ready_to_claimed_seconds'], 40)
        self.assertIsNone(first['accepted_at'])
        self.assertIsNone(first['claimed_to_accepted_seconds'])
        self.assertEqual(second['claimed_to_accepted_seconds'], 10)

    def test_predecessor_requires_exact_current_succeeded_attempt(self):
        ancestor = job('ancestor')
        ancestor.update(state='succeeded', attempts=[dict(number=1, accepted_at=clock(1))])
        previous = job('previous', predecessor='ancestor')
        previous['attempts'] = [dict(number=1, accepted_at=clock(4)), dict(number=2)]
        current = job(predecessor='previous')
        current['attempts'] = [dict(number=1, claimed_at=clock(20))]
        state = {'jobs': [ancestor, previous, current]}
        for phase in ('claimed', 'failed', 'stale', 'succeeded'):
            previous['state'] = phase
            self.assertIsNone(timings(state)[-1]['predecessor_acceptance_to_claim_seconds'])
        previous['attempts'][-1]['accepted_at'] = clock(15)
        self.assertEqual(timings(state)[-1]['predecessor_acceptance_to_claim_seconds'], 5)
        previous['attempts'][-1]['accepted_at'] = clock(25)
        self.assertIsNone(timings(state)[-1]['predecessor_acceptance_to_claim_seconds'])
        current['predecessor'] = 'missing'
        self.assertIsNone(timings(state)[-1]['predecessor_acceptance_to_claim_seconds'])

    def test_invalid_naive_and_nonfinite_clocks_are_unknown(self):
        current = job()
        invalid = (None, '', 'not-a-date', '2026-12-05T00:00:10',
                   '2026-12-05', float('nan'), float('inf'), 12, True,
                   '2026-12-05T00:00:10+99:00')
        for value in invalid:
            with self.subTest(value=value):
                current['attempts'] = [dict(number=1, claimed_at=value, accepted_at=clock(20),
                                            ready_at=clock(1), worker_completed_at=clock(15))]
                row = timings({'jobs': [current]})[0]
                self.assertIsNone(row['claimed_at'])
                self.assertIsNone(row['ready_to_claimed_seconds'])
                self.assertIsNone(row['claimed_to_accepted_seconds'])
                self.assertIsNone(row['readiness_to_claim_seconds'])
                self.assertIsNone(row['claim_to_worker_completion_seconds'])

    def test_reversed_intervals_are_unknown_but_zero_and_timezones_are_real(self):
        current = job()
        current['attempts'] = [dict(number=1, ready_at=clock(21), claimed_at=clock(20),
                                    worker_completed_at=clock(19), first_collect_at=clock(18),
                                    validated_at=clock(17), accepted_at=clock(16), admitted_at=clock(16),
                                    retry_delay_recorded_at=clock(15), retry_not_before=clock(14))]
        row = timings({'jobs': [current]})[0]
        self.assertEqual(row['ready_to_claimed_seconds'], 20)
        for key, value in row.items():
            if key.endswith('_seconds') and key != 'ready_to_claimed_seconds':
                self.assertIsNone(value, key)
        current['attempts'] = [dict(number=2, ready_at='2026-12-05T01:00:20+01:00',
                                    claimed_at='2026-12-05T00:00:20Z',
                                    worker_completed_at=clock(20))]
        row = timings({'jobs': [current]})[0]
        self.assertEqual(row['readiness_to_claim_seconds'], 0)
        self.assertEqual(row['claim_to_worker_completion_seconds'], 0)

    def test_statistics_include_only_real_observations_per_interval(self):
        rows = [
            {'readiness_to_claim_seconds': 0, 'provider_delay_seconds': 7},
            {'readiness_to_claim_seconds': 4.5, 'provider_delay_seconds': None},
        ]
        for value in (None, True, False, '3', float('nan'), float('inf'),
                      -float('inf'), -1, 10 ** 400):
            rows.append({'readiness_to_claim_seconds': value})
        before = deepcopy(rows)
        summary = statistics(rows)
        self.assertEqual(summary['readiness_to_claim_seconds'], {'count': 2, 'values': [0, 4.5]})
        self.assertEqual(summary['provider_delay_seconds'], {'count': 1, 'values': [7]})
        self.assertEqual(summary['worker_completion_to_first_collect_seconds'], {'count': 0, 'values': []})
        self.assertTrue(all(set(value) == {'count', 'values'} for value in summary.values()))
        # NaN does not equal itself, so compare the immutable finite input rows.
        self.assertEqual(rows[:2], before[:2])
        self.assertEqual(statistics([])['provider_delay_seconds'], {'count': 0, 'values': []})


if __name__ == '__main__':
    unittest.main()
