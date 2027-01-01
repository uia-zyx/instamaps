"""Deterministic control-flow tests; DB/broker calls are mocked, not integration evidence."""
import contextlib
import json
import logging
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import dispatcher
import jobs
import publisher

TRACEPARENT='00-0123456789abcdef0123456789abcdef-0123456789abcdef-01'


class Result:
    def __init__(self,row=None): self.row=row
    def fetchone(self): return self.row


class FakeDB:
    def __init__(self, trace, label, rows=()):
        self.trace=trace; self.label=label; self.rows=iter(rows)
    def __enter__(self):
        self.trace.append((self.label,'enter')); return self
    def __exit__(self,exc_type,*_):
        self.trace.append((self.label,'rollback' if exc_type else 'commit'))
    @contextlib.contextmanager
    def transaction(self):
        yield
    def execute(self,sql,params=()):
        sql=' '.join(sql.split()); self.trace.append((self.label,'sql',sql,params))
        # Tests supply rows only to queries returning a row.
        returns=sql.startswith('SELECT ') or ' RETURNING ' in sql
        return Result(next(self.rows,None) if returns else None)


class FakeProducer:
    def __init__(self, trace, fail=False):self.trace=trace; self.fail=fail; self.callback=None
    def produce(self,topic,*,key,value,on_delivery,headers=None):
        self.trace.append(('kafka','produce',topic,key,json.loads(value))); self.callback=on_delivery
        if headers is not None: self.trace.append(('kafka','headers',headers))
    def flush(self,_):
        self.trace.append(('kafka','flush')); self.callback(RuntimeError('unconfirmed') if self.fail else None,None); return 0


class FakeMessage:
    def __init__(self,payload,headers=None): self.payload=payload; self._headers=headers
    def headers(self): return self._headers
    def value(self): return json.dumps(self.payload).encode()
    def topic(self): return 'instamaps.events.v1'
    def partition(self): return 2
    def offset(self): return 3


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.event=str(uuid4()); self.payload={'event_id':self.event,'type':'post.created','post_id':7}; self.trace=[]
    def row(self): return {'id':self.event,'topic':'post.created','payload':dict(self.payload,private='remove')}
    def sql_calls(self,pattern): return [x for x in self.trace if len(x)>2 and x[1]=='sql' and pattern in x[2]]
    def test_outbox_commit_only_after_ack(self):
        db=FakeDB(self.trace,'outbox',[self.row()]); producer=FakeProducer(self.trace)
        with patch.object(publisher,'connect',return_value=db):
            self.assertTrue(publisher.publish_one(producer))
        sent=next(x for x in self.trace if x[:2]==('kafka','produce'))
        self.assertEqual(sent[-1],self.payload)
        update=self.sql_calls('SET published_at=now()')[0]
        self.assertLess(self.trace.index(('kafka','flush')),self.trace.index(update))
        self.assertLess(self.trace.index(update),self.trace.index(('outbox','commit')))
    def test_broker_error_does_not_consume_row(self):
        with patch.object(publisher,'connect',return_value=FakeDB(self.trace,'outbox',[self.row()])):
            with self.assertRaises(RuntimeError): publisher.publish_one(FakeProducer(self.trace,fail=True))
        self.assertFalse(self.sql_calls('SET published_at=now()'))
        self.assertIn(('outbox','rollback'),self.trace)
    def test_outbox_traceparent_sent_only_in_kafka_headers(self):
        row=dict(self.row(),traceparent=TRACEPARENT)
        with patch.object(publisher,'connect',return_value=FakeDB(self.trace,'outbox',[row])):
            self.assertTrue(publisher.publish_one(FakeProducer(self.trace)))
        sent=next(x for x in self.trace if x[:2]==('kafka','produce'))
        self.assertEqual(sent[-1],self.payload)
        self.assertIn(('kafka','headers',[('traceparent',TRACEPARENT.encode('ascii'))]),self.trace)
        self.assertNotIn('traceparent',sent[-1])
        self.assertIn('o.traceparent',self.sql_calls('SELECT o.id')[0][2])
    def test_outbox_malformed_traceparent_does_not_block_delivery(self):
        row=dict(self.row(),traceparent='invalid-http-credentials')
        with patch.object(publisher,'connect',return_value=FakeDB(self.trace,'outbox',[row])):
            self.assertTrue(publisher.publish_one(FakeProducer(self.trace)))
        self.assertTrue(self.sql_calls('SET published_at=now()'))
        self.assertFalse(any(x[:2]==('kafka','headers') for x in self.trace))
    def test_invalid_outbox_is_quarantined_without_delivery(self):
        row=dict(self.row(),topic='post.deleted')
        with patch.object(publisher,'connect',return_value=FakeDB(self.trace,'outbox',[row])):
            self.assertTrue(publisher.publish_one(FakeProducer(self.trace)))
        self.assertTrue(self.sql_calls('INSERT INTO public.instamaps_outbox_invalid'))
        self.assertFalse(any(x[0]=='kafka' for x in self.trace))
    def test_receipt_before_enqueue(self):
        receipt={'status':'received','event_type':'post.created','payload':self.payload}
        def enqueue(*_,**kwargs): self.trace.append(('celery','enqueue',kwargs))
        with patch.object(dispatcher,'connect',side_effect=[FakeDB(self.trace,'receipt',[receipt]),FakeDB(self.trace,'mark')]), \
             patch.object(dispatcher.process_event,'apply_async',side_effect=enqueue):
            dispatcher.handoff(FakeMessage(self.payload))
        sent=next(x for x in self.trace if x[:2]==('celery','enqueue'))
        self.assertEqual(sent[2]['args'],[self.event]); self.assertLess(self.trace.index(('receipt','commit')),self.trace.index(sent))
        self.assertLess(self.trace.index(sent), self.trace.index(self.sql_calls("SET status='queued'")[0]))
    def test_dispatch_traceparent_in_durable_receipt_and_celery_header_only(self):
        receipt={'status':'received','event_type':'post.created','payload':self.payload,'traceparent':TRACEPARENT}
        def enqueue(*_,**kwargs): self.trace.append(('celery','enqueue',kwargs))
        message=FakeMessage(self.payload,[('traceparent',TRACEPARENT.encode()),('baggage',b'ignore')])
        with patch.object(dispatcher,'connect',side_effect=[FakeDB(self.trace,'receipt',[receipt]),FakeDB(self.trace,'mark')]), \
             patch.object(dispatcher.process_event,'apply_async',side_effect=enqueue):
            dispatcher.handoff(message)
        receipt_sql=self.sql_calls('INSERT INTO public.instamaps_event_jobs')[0]
        self.assertEqual(receipt_sql[3][-1],TRACEPARENT)
        sent=next(x for x in self.trace if x[:2]==('celery','enqueue'))
        self.assertEqual(sent[2],{'args':[self.event],'task_id':self.event,'headers':{'traceparent':TRACEPARENT}})
        self.assertLess(self.trace.index(('receipt','commit')),self.trace.index(sent))
    def test_dispatch_ambiguous_context_does_not_block_job(self):
        receipt={'status':'received','event_type':'post.created','payload':self.payload}
        message=FakeMessage(self.payload,[('traceparent',TRACEPARENT.encode()),('traceparent',TRACEPARENT.encode())])
        with patch.object(dispatcher,'connect',side_effect=[FakeDB(self.trace,'receipt',[receipt]),FakeDB(self.trace,'mark')]), \
             patch.object(dispatcher.process_event,'apply_async') as send:
            dispatcher.handoff(message)
        self.assertIsNone(self.sql_calls('INSERT INTO public.instamaps_event_jobs')[0][3][-1])
        send.assert_called_once_with(args=[self.event],task_id=self.event)
    def test_enqueue_failure_has_durable_receipt_no_false_queued(self):
        receipt={'status':'received','event_type':'post.created','payload':self.payload}
        with patch.object(dispatcher,'connect',return_value=FakeDB(self.trace,'receipt',[receipt])), \
             patch.object(dispatcher.process_event,'apply_async',side_effect=RuntimeError('redis down')):
            with self.assertRaises(RuntimeError): dispatcher.handoff(FakeMessage(self.payload))
        self.assertIn(('receipt','commit'),self.trace); self.assertFalse(self.sql_calls("SET status='queued'"))
    def test_terminal_receipt_does_not_submit_duplicate(self):
        receipt={'status':'succeeded','event_type':'post.created','payload':self.payload}
        with patch.object(dispatcher,'connect',return_value=FakeDB(self.trace,'receipt',[receipt])), \
             patch.object(dispatcher.process_event,'apply_async') as send:
            dispatcher.handoff(FakeMessage(self.payload)); send.assert_not_called()
    def test_worker_duplicate_has_no_effect(self):
        row={'status':'succeeded','event_type':'post.created','attempts':1}
        with patch.object(jobs,'connect',return_value=FakeDB(self.trace,'job',[row])), \
             patch.object(jobs,'project_post') as projection:
            self.assertEqual(jobs.run_job(self.event),('post.created','duplicate',1)); projection.assert_not_called()
        self.assertEqual(len(self.sql_calls('UPDATE public.instamaps_event_jobs')),0)
    def test_worker_failure_is_durable_on_attempt_five(self):
        row={'status':'retrying','event_type':'post.created','attempts':4,'payload':self.payload}
        with patch.object(jobs,'connect',return_value=FakeDB(self.trace,'job',[row])), \
             patch.object(jobs,'project_post',side_effect=ValueError('not logged')):
            self.assertEqual(jobs.run_job(self.event),('post.created','failed',5))
        update=self.sql_calls('UPDATE public.instamaps_event_jobs')[0]
        self.assertEqual(update[-1][:3],('failed',5,'ValueError')); self.assertIn(('job','commit'),self.trace)
    def test_current_hidden_post_removes_projection(self):
        db=FakeDB(self.trace,'index',[{'status':'draft'}])
        self.assertEqual(jobs.project_post(db,7),{'indexed':False})
        self.assertTrue(self.sql_calls('DELETE FROM public.instamaps_post_index')); self.assertFalse(self.sql_calls('INSERT INTO'))
    def test_stale_job_recovery_reuses_event_id(self):
        def enqueue(*_,**kwargs):self.trace.append(('celery','enqueue',kwargs))
        with patch.object(dispatcher,'connect',return_value=FakeDB(self.trace,'recovery',[{'event_id':self.event},None])), \
             patch.object(dispatcher.process_event,'apply_async',side_effect=enqueue):
            dispatcher.recover_stale(limit=2)
        send=next(x for x in self.trace if x[:2]==('celery','enqueue'))
        self.assertEqual(send[2],{'args':[self.event],'task_id':self.event})
        self.assertTrue(self.sql_calls('FOR UPDATE SKIP LOCKED')); self.assertTrue(self.sql_calls("SET status='queued'"))

    def test_stale_job_recovery_reuses_only_stored_traceparent(self):
        row={'event_id':self.event,'event_type':'post.created','traceparent':TRACEPARENT}
        with patch.object(dispatcher,'connect',return_value=FakeDB(self.trace,'recovery',[row])), \
             patch.object(dispatcher.process_event,'apply_async') as send:
            dispatcher.recover_stale(limit=1)
        send.assert_called_once_with(args=[self.event],task_id=self.event,headers={'traceparent':TRACEPARENT})
        self.assertTrue(self.sql_calls('FOR UPDATE SKIP LOCKED'))
        self.assertTrue(self.sql_calls("SET status='queued'"))
    def test_stale_job_recovery_rejects_malformed_stored_context(self):
        row={'event_id':self.event,'event_type':'post.created','traceparent':'invalid-credentials'}
        with patch.object(dispatcher,'connect',return_value=FakeDB(self.trace,'recovery',[row])), \
             patch.object(dispatcher.process_event,'apply_async') as send:
            dispatcher.recover_stale(limit=1)
        send.assert_called_once_with(args=[self.event],task_id=self.event)
    def test_private_celery_lifecycle_drops_info_and_redacts_warning(self):
        f=jobs._PrivateCeleryLifecycle()
        record=logging.LogRecord('celery.app.trace',logging.INFO,__file__,1,'Task %s',('private-id',),None)
        self.assertFalse(f.filter(record))
        try:
            raise ValueError('private body and broker URL')
        except ValueError:
            exc_info=sys.exc_info()
        record=logging.LogRecord('celery.worker.request',logging.ERROR,__file__,1,'Task %s',('private-id',),exc_info)
        self.assertTrue(f.filter(record))
        self.assertEqual(record.getMessage(),'Celery lifecycle issue (details redacted): ValueError')
        self.assertIsNone(record.exc_info)
        self.assertIsNone(record.exc_text)
        self.assertIsNone(record.stack_info)
    def test_celery_retry_keeps_only_canonical_traceparent(self):
        task=jobs.process_event
        if not hasattr(task,'push_request'):
            self.skipTest('lightweight mock lacks actual Celery request stack')
        task.push_request(headers={'traceparent':TRACEPARENT,'baggage':'ignore','custom':'ignore'},retries=0)
        try:
            with patch.object(jobs,'run_job',return_value=('post.created','retrying',1)), \
                 patch.object(task,'retry',side_effect=RuntimeError('retry sentinel')) as retry:
                with self.assertRaisesRegex(RuntimeError,'retry sentinel'):
                    task.run(self.event)
            self.assertEqual(retry.call_args.kwargs['headers'],{'traceparent':TRACEPARENT})
        finally:
            task.pop_request()

if __name__=='__main__':unittest.main()
