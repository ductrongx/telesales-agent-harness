import asyncio
import unittest

from ecommerce_callcenter_agent.audio.service import AudioBusyError, AudioService


class AudioServiceQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_queue_is_bounded_and_released_after_cancel(self):
        started = asyncio.Event()
        release = asyncio.Event()

        class Pipeline:
            async def process(self, file, metadata):
                started.set()
                await release.wait()
                return "ok"

        service = AudioService(Pipeline(), max_concurrent=1, max_waiting=1)
        first = asyncio.create_task(service.process(None, None))
        await started.wait()
        second = asyncio.create_task(service.process(None, None))
        await asyncio.sleep(0)
        with self.assertRaises(AudioBusyError):
            await service.process(None, None)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        release.set()
        self.assertEqual(await second, "ok")
        self.assertEqual(await service.process(None, None), "ok")


if __name__ == "__main__":
    unittest.main()
