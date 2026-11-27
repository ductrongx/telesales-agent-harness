"""Committed callback changes are available to all staff without leaking message data."""
import asyncio
import json
import unittest
from contextlib import asynccontextmanager

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.chat.errors import ChatError
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_harness import ScriptedClient


class CallbackEventFeedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = ChatStore(':memory:')
        self.store.migrate()
        self.chat = ChatService(self.store, AgentRuntime(ScriptedClient('Dạ.')))

        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=self.chat.runtime, chat=self.chat)

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.conversation = self.store.create_conversation(
            channel='hotline', call_date='2026-11-26', identifiers={'phone': '0901234567'})

    async def asyncTearDown(self):
        await self.lifespan.__aexit__(None, None, None)
        self.store.close()

    async def read_feed(self, query=b''):
        sent, done, disconnected = [], asyncio.Event(), False
        async def receive():
            nonlocal disconnected
            if not disconnected:
                disconnected = True
                return {'type': 'http.request', 'body': b'', 'more_body': False}
            await done.wait()
            return {'type': 'http.disconnect'}
        async def send(message):
            sent.append(message)
            if message['type'] == 'http.response.body' and b'callback.' in message.get('body', b''):
                done.set()
        scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
                 'method': 'GET', 'scheme': 'http', 'path': '/staff/callback-events',
                 'raw_path': b'/staff/callback-events', 'query_string': query,
                 'headers': [], 'client': ('127.0.0.1', 1), 'server': ('test', 80)}
        await asyncio.wait_for(self.app(scope, receive, send), 3)
        return sent

    async def test_committed_changes_are_replayable_and_minimal(self):
        row = self.store.record_callback(self.conversation['id'], turn_id='t1',
                                         callback_at='2026-11-27T15:00', note='private')
        self.store.resolve_callback(row['id'], outcome='noanswer', staff_id='s1')
        changes = self.store.list_callback_events()
        self.assertEqual([e['type'] for e in changes], ['callback.scheduled', 'callback.updated'])
        frames = await self.read_feed(f"after_id={changes[0]['id']}".encode())
        body = b''.join(m.get('body', b'') for m in frames).decode()
        self.assertIn('event: callback.updated', body)
        self.assertIn(json.dumps({'id': row['id'], 'conversation_id': self.conversation['id']},
                                 separators=(',', ':')), body)
        self.assertNotIn('0901234567', body)
        self.assertNotIn('private', body)

    async def test_rollback_publishes_no_callback_event(self):
        with self.assertRaises(RuntimeError):
            with self.store.transaction():
                self.store.record_callback(self.conversation['id'], turn_id='t1',
                                           callback_at='2026-11-27T15:00')
                raise RuntimeError('storage failed')
        self.assertEqual(self.store.list_callbacks(), [])
        self.assertEqual(self.store.list_callback_events(), [])

    async def test_a_bad_notice_rolls_back_the_whole_observer_batch(self):
        with self.assertRaises(ChatError):
            self.chat.coordinator._consume_callbacks(self.conversation['id'], {
                'turn_id': 't1', 'callback_notices': [
                    {'turn_id': 't1', 'callback_at': '2026-11-27T15:00'},
                    {'turn_id': 't1', 'callback_at': 'not-a-date'},
                ]})
        self.assertEqual(self.store.list_callbacks(), [])
        self.assertEqual(self.store.list_callback_events(), [])
