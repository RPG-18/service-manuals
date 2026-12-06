"""Replay structured omp results, with one offline test through real CLI commands."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from scripts import manual_pipeline as pipeline
from scripts.docling_manual import atomic_json
from scripts.manual_pipeline_omp import ManualPipelineBridge
from tests.test_manual_packet import PacketFixture


# Field shapes observed in injected task/bash and proc://. IDs/models here are
# fixture values; human-facing tool text is deliberately not parseable.
def runtime(worker, kind='task', status='completed', model=None, time=None):
    item = dict(id=worker, type=kind, status=status, settledAtMs=time)
    if model is not None:
        item.update(resolvedModelIdentity=model, agentUrlId=worker)
    return dict(text='notification is not the machine contract', details=dict(proc=dict(job=item)))


def progress(index, worker, role='task', **kw):
    return dict(index=index, id=worker, agent=role, status='pending', **kw)


class Transport:
    def __init__(self):
        self.task_response = {}
        self.observed = {}
        self.reads = []
        self.tasks = []
        self.bashes = []

    async def read(self, params):
        worker = params['path'].removeprefix('proc://')
        self.reads.append(worker)
        return self.observed[worker]

    async def task(self, params):
        self.tasks.append(params)
        if isinstance(self.task_response, BaseException):
            raise self.task_response
        return self.task_response

    async def bash(self, params):
        self.bashes.append(params)
        return dict(text='no authoritative stdout', details=dict(async_unused=True) | {
            'async': dict(state='running', type='bash', jobId='ActualBash')})


class InMemoryCLI(ManualPipelineBridge):
    """Only the CLI is substituted; claim identity comes from a canonical state file."""
    def __init__(self, tool, run):
        super().__init__(tool, run=run, owner='owner')
        self.commands = []
        self.events = []
        self.assignments = []
        self.jobs = []
        self.replies = {}
        self.interrupt = False
        self.state_path = self.run / 'pipeline/state.json'
        self.state_path.parent.mkdir()
        self.save()

    def save(self):
        self.state_path.write_text(json.dumps({'jobs': self.jobs}))

    async def _cli(self, action, *argv):
        args = dict(zip(argv[::2], argv[1::2]))
        self.commands.append(action)
        if action in {'advance', 'dispatch'}:
            if action == 'advance':
                events = json.loads(args['--completions'].read_text())['events']
                for event in events:
                    key = (event['job'], event['attempt'])
                    if key in self.replies and self.replies[key] != event:
                        raise RuntimeError('Conflicting persisted completion event')
                    self.replies[key] = event
                self.events.append(events)
            if self.interrupt:
                raise asyncio.CancelledError
            assignments, self.assignments = self.assignments, []
            return dict(assignments=assignments)
        job = next(j for j in self.jobs if j['id'] == args['--job'])
        actor = args['--actor-id']
        if job['kind'] == 'review' and actor != pipeline.REVIEWER:
            raise RuntimeError('attach: Wrong actor identity')
        attempt = job['attempts'][-1]
        attempt.update(worker_id=args['--worker-id'], actor_id=actor)
        self.save()
        return attempt

    def issue(self, kind, *, attached=None, actor=None, started=True):
        job = f'job-{len(self.jobs) + 1:06d}'
        role = 'manual-review' if kind == 'review' else pipeline.TRANSLATOR if kind == 'draft' else 'task'
        directory = Path('pipeline') / job / 'attempt-0001'
        path = self.run / directory
        path.mkdir(parents=True)
        assignment = dict(job=job, attempt=1, kind=kind, owner=self.owner, actor=role,
                          packet_path=str(path / 'packet.json'), reply_path=str(path / 'reply.json'),
                          argv=['printf', 'local replay only'])
        atomic_json(path / 'assignment.json', assignment)
        self.jobs.append(dict(id=job, kind=kind, attempts=[dict(number=1, directory=str(directory),
            worker_id=attached, actor_id=actor, owner=self.owner)]))
        self.save()
        if not started:
            self.assignments.append(assignment)
        return assignment


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.transport = Transport()
        self.bridge = InMemoryCLI(self.transport, Path(temp.name))

    async def step(self, *ids):
        return await self.bridge.step(agent_slots=2, api_slots=2, completed_workers=ids)

    async def test_mixed_spawn_and_out_of_order_completions_before_one_refill(self):
        editor = self.bridge.issue('postedit', started=False)
        review = self.bridge.issue('review', started=False)
        draft = self.bridge.issue('draft', started=False)
        self.transport.task_response = dict(details={'async': dict(jobId='ActualEdit', type='task'), 'results': [],
            'progress': [progress(1, 'ActualReview', 'manual-review', resolvedModelIdentity=pipeline.REVIEWER),
                         progress(0, 'ActualEdit')]})
        result = await self.step()
        self.assertEqual({e['worker_id']: e['job'] for e in result['spawned']},
                         {'ActualEdit': editor['job'], 'ActualReview': review['job'], 'ActualBash': draft['job']})
        batch, = self.transport.tasks
        self.assertNotIn('agent', batch['tasks'][0])
        self.assertEqual(batch['tasks'][1]['agent'], 'manual-review')
        self.assertIn('check-reply', batch['tasks'][0]['task'])
        self.assertEqual(self.bridge.commands, ['dispatch', 'attach', 'attach'])
        self.assertTrue(self.transport.bashes[0]['async'])
        self.transport.observed = {
            'ActualEdit': runtime('ActualEdit', model='actual/editor', time=1796568000000),
            'ActualReview': runtime('ActualReview', model=pipeline.REVIEWER),
            'ActualBash': runtime('ActualBash', 'bash', 'failed', time=1796568000123),
        }
        await self.step('ActualBash', 'ActualReview', 'ActualEdit')
        self.assertEqual(self.bridge.commands[-2:], ['attach', 'advance'])
        self.assertEqual(self.transport.reads, ['ActualBash', 'ActualReview', 'ActualEdit'])
        events, = self.bridge.events
        self.assertEqual([(e['worker_id'], e['job'], e['outcome']) for e in events],
            [('ActualBash', draft['job'], 'failed'), ('ActualReview', review['job'], 'completed'),
             ('ActualEdit', editor['job'], 'completed')])
        self.assertIsNone(events[1]['worker_completed_at'])
        self.assertEqual(events[0]['worker_completed_at'], '2026-12-06T14:40:00.123000+00:00')

    async def test_sync_results_by_index_without_runtime_lookup(self):
        first = self.bridge.issue('postedit', started=False)
        second = self.bridge.issue('postedit', started=False)
        self.transport.task_response = dict(details=dict(results=[
            dict(index=1, id='SyncTwo', agent='task', exitCode=0, resolvedModelIdentity='actual/editor'),
            dict(index=0, id='SyncOne', agent='task', exitCode=1, aborted=True, resolvedModelIdentity='actual/editor')]))
        initial = await self.step()
        self.assertCountEqual(initial['completed_inline'], ['SyncOne', 'SyncTwo'])
        await self.step('SyncOne', 'SyncTwo')
        self.assertEqual(self.transport.reads, [])
        events, = self.bridge.events
        self.assertEqual([(e['job'], e['outcome'], e['worker_completed_at']) for e in events],
                         [(first['job'], 'failed', None), (second['job'], 'completed', None)])

    async def test_partial_batch_preserves_identified_worker_and_missing_claim(self):
        identified = self.bridge.issue('postedit', started=False)
        missing = self.bridge.issue('review', started=False)
        self.transport.task_response = dict(text='worker MissingMaybe spawned successfully', details={
            'async': dict(jobId='Identified', type='task'),
            'progress': [progress(0, 'Identified', resolvedModelIdentity='actual/editor')]})
        with self.assertRaisesRegex(ValueError, 'Missing per-worker'):
            await self.step()
        self.assertEqual(self.bridge.jobs[0]['attempts'][0]['worker_id'], 'Identified')
        self.assertEqual(self.bridge.jobs[0]['attempts'][0]['actor_id'], 'actual/editor')
        untouched = dict(self.bridge.jobs[1]['attempts'][0])
        self.assertIsNone(untouched['worker_id'])
        self.transport.observed['Identified'] = runtime('Identified', model='actual/editor', time=1234)
        await self.step('Identified')
        self.assertEqual(self.bridge.events[0][0]['job'], identified['job'])
        self.assertEqual(self.bridge.events[0][0]['outcome'], 'completed')
        self.assertEqual(self.bridge.jobs[1]['id'], missing['job'])
        self.assertEqual(self.bridge.jobs[1]['attempts'][0], untouched)
        await self.step()
        self.assertEqual(len(self.transport.tasks), 1)

    async def test_fresh_bridge_collects_persisted_inline_terminal_without_runtime(self):
        assignment = self.bridge.issue('postedit', started=False)
        self.transport.task_response = dict(details=dict(results=[dict(
            index=0, id='Inline', agent='task', exitCode=0, settledAtMs=1234,
            resolvedModelIdentity='actual/editor', result='worker output must not be copied')]))
        await self.step()
        path = Path(assignment['packet_path']).with_name('omp-terminal.json')
        original = path.read_bytes()
        receipt = json.loads(original)
        self.assertNotIn('result', receipt['terminal'])
        self.assertNotIn('worker output', original.decode())
        fresh = ManualPipelineBridge(self.transport, run=self.bridge.run, owner=self.bridge.owner)
        fresh._cli = self.bridge._cli
        await fresh.step(agent_slots=0, api_slots=0, completed_workers=['Inline'])
        event, = self.bridge.events[0]
        self.assertEqual((event['job'], event['attempt'], event['worker_id'], event['outcome']),
                         (assignment['job'], 1, 'Inline', 'completed'))
        self.assertEqual(event['worker_completed_at'], '1970-01-01T00:00:01.234000+00:00')
        self.assertEqual(self.bridge.jobs[0]['attempts'][0]['actor_id'], 'actual/editor')
        self.assertEqual(self.transport.reads, [])
        self.assertEqual(path.read_bytes(), original)
        self.bridge._save_terminal('Inline', 'actual/editor', receipt['terminal'])
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, 'conflicting terminal receipt'):
            self.bridge._save_terminal('Inline', 'actual/editor', dict(receipt['terminal'], exitCode=1))
        self.assertEqual(path.read_bytes(), original)
        for field in ('run', 'owner', 'job', 'attempt', 'job_kind', 'worker_id', 'actor_id'):
            with self.subTest(field=field):
                path.write_text(json.dumps(dict(receipt, **{field: 'foreign'})))
                with self.assertRaisesRegex(ValueError, 'terminal receipt .* mismatch'):
                    await fresh.step(agent_slots=0, api_slots=0, completed_workers=['Inline'])
        path.write_text(json.dumps(dict(receipt, terminal=dict(receipt['terminal'],
                                                               resolvedModelIdentity='foreign'))))
        with self.assertRaisesRegex(ValueError, 'terminal receipt actor mismatch'):
            await fresh.step(agent_slots=0, api_slots=0, completed_workers=['Inline'])
        self.assertEqual(self.transport.reads, [])

    async def test_ambiguous_batch_identities_remain_fail_closed(self):
        assignments = [self.bridge.issue('postedit', started=False),
                       self.bridge.issue('postedit', started=False)]
        cases = [
            dict(progress=[progress(0, 'Duplicate'), progress(1, 'Duplicate')],
                 **{'async': dict(jobId='Duplicate', type='task')}),
            dict(progress=[progress(0, 'First'), progress(0, 'Second')]),
            dict(progress=[progress(2, 'OutOfRange')]),
            dict(progress=[progress(0, 'Progress')],
                 results=[dict(index=0, id='Different', agent='task', exitCode=0)]),
            dict(results=[dict(index=0, id='WrongRole', agent='manual-review', exitCode=0)]),
        ]
        for details in cases:
            with self.subTest(details=details):
                self.transport.task_response = dict(details=details)
                with self.assertRaisesRegex(ValueError, 'Ambiguous|Duplicate|Conflicting'):
                    await self.bridge._spawn_tasks(assignments)
                self.assertEqual(self.bridge.workers, {})
                self.assertFalse(any(a['worker_id'] for j in self.bridge.jobs for a in j['attempts']))

    async def test_running_reply_and_unknown_model_do_not_release_claims(self):
        working = self.bridge.issue('postedit', attached='Running', actor='actual/editor')
        self.bridge.issue('review', attached='UnknownModel', actor=pipeline.REVIEWER)
        Path(working['reply_path']).write_text('a reply is not proof of stop')
        self.transport.observed = dict(Running=runtime('Running', status='running', model='actual/editor'),
                                       UnknownModel=runtime('UnknownModel'))
        result = await self.step('Running', 'UnknownModel')
        self.assertEqual(self.bridge.events, [[]])
        self.assertEqual(set(result['deferred']), {'Running', 'UnknownModel'})
        self.assertEqual(self.bridge.commands, ['advance'])

    async def test_wrong_reviewer_and_foreign_worker_are_rejected(self):
        self.bridge.issue('review', started=False)
        self.transport.task_response = dict(details={'async': dict(jobId='Wrong', type='task'), 'progress': [
            progress(0, 'Wrong', 'manual-review', resolvedModelIdentity='actual/editor')]})
        with self.assertRaisesRegex(RuntimeError, 'Wrong actor identity'):
            await self.step()
        self.assertEqual(self.bridge.commands, ['dispatch', 'attach'])
        self.assertEqual(len(self.transport.tasks), 1)
        with self.assertRaisesRegex(ValueError, 'no unique job'):
            await self.step('ForeignWorker')
        self.assertEqual(self.transport.reads, [])

    async def test_duplicate_and_conflicting_completion_is_not_spawned_again(self):
        self.bridge.issue('postedit', attached='Editor', actor='actual/editor')
        self.transport.observed['Editor'] = runtime('Editor', model='actual/editor', time=1234)
        with self.assertRaisesRegex(ValueError, 'distinct'):
            await self.step('Editor', 'Editor')
        await self.step('Editor')
        await self.step('Editor')
        self.assertEqual(self.bridge.events[0], self.bridge.events[1])
        self.transport.observed['Editor'] = runtime('Editor', model='actual/editor', time=1235)
        with self.assertRaisesRegex(RuntimeError, 'Conflicting persisted'):
            await self.step('Editor')
        self.assertEqual(self.transport.tasks, [])

    async def test_ambiguous_spawn_and_interrupt_never_relaunch_claimed_assignment(self):
        self.bridge.issue('postedit', started=False)
        self.bridge.issue('review', started=False)
        self.transport.task_response = dict(details={'async': dict(jobId='OnlyFirst', type='task')})
        with self.assertRaisesRegex(ValueError, 'Missing per-worker'):
            await self.step()
        await self.step()
        self.assertEqual(len(self.transport.tasks), 1)
        self.assertFalse(any(a['worker_id'] for j in self.bridge.jobs for a in j['attempts']))
        self.bridge.interrupt = True
        with self.assertRaises(asyncio.CancelledError):
            await self.step()
        self.assertEqual(len(self.transport.tasks), 1)
        self.bridge.interrupt = False
        self.bridge.issue('postedit', started=False)
        self.transport.task_response = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.step()
        await self.step()
        self.assertEqual(len(self.transport.tasks), 2)


class OfflineReplayTools(Transport):
    """Execute real dispatcher CLI and a local stand-in, never a model/API worker."""
    def __init__(self, reply):
        super().__init__()
        self.reply = reply
        self.process = None

    async def bash(self, params):
        self.bashes.append(params)
        assert not params['async'], 'Offline replay must not start a provider worker'
        result = subprocess.run(['/bin/sh', '-c', params['command']], capture_output=True, timeout=30)
        return dict(text=result.stdout.decode(), details={})

    async def task(self, params):
        self.tasks.append(params)
        task, = params['tasks']
        path = Path(task['task'].split('Read all of ', 1)[1].split(' (immutable', 1)[0])
        assignment = json.loads(path.read_bytes())
        reply = json.dumps(self.reply | {'packet_id': assignment['packet_id']})
        self.process = subprocess.Popen([sys.executable, '-B', '-c',
            'from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2])',
            assignment['reply_path'], reply])
        return dict(details={'async': dict(jobId='LocalReplay', type='task'),
                             'progress': [progress(0, 'LocalReplay', 'manual-review')]})

    def settle(self):
        assert self.process.wait(timeout=10) == 0
        self.observed['LocalReplay'] = runtime('LocalReplay', model=pipeline.REVIEWER, time=1796568000123)


class OfflineBridgeSmoke(PacketFixture, unittest.TestCase):
    def test_real_dispatch_attach_advance_and_idempotent_replay(self):
        self.add(1, reason='Unreadable tolerance')
        self.direct(1)
        self.manifest['pages']['1']['translator_id'] = pipeline.TRANSLATOR
        self.save()
        pipeline.init(SimpleNamespace(run=self.run))
        pipeline.enqueue(SimpleNamespace(run=self.run, pages='1', context_pages=None, model=None,
                                         edition=None, market=None, section=None))
        finding = dict(id='source', field=1, severity='major', status='source_blocked',
                       explanation='Unreadable tolerance', resolution=None)
        tools = OfflineReplayTools(dict(pages={'1': self.review_reply(1, [finding])}))

        def new_bridge():
            bridge = ManualPipelineBridge(tools, run=self.run, owner='offline')
            bridge.python = Path(sys.executable)
            return bridge

        bridge = new_bridge()
        first = asyncio.run(bridge.step(agent_slots=1, api_slots=0))
        self.assertEqual(first['spawned'][0]['worker_id'], 'LocalReplay')
        tools.settle()
        steps = lambda: asyncio.run(bridge.step(agent_slots=1, api_slots=0, completed_workers=['LocalReplay']))
        result = steps()
        self.assertEqual(result['collections'][0]['result']['phase'], 'source_blocked')
        # A fresh kernel can resolve an already attached worker from the queue.
        bridge = new_bridge()
        self.assertEqual(steps()['collections'], result['collections'])
        self.assertEqual(len(tools.tasks), 1)
        tools.observed['LocalReplay']['details']['proc']['job']['settledAtMs'] += 1
        with self.assertRaisesRegex(RuntimeError, 'Conflicting persisted completion event'):
            steps()
