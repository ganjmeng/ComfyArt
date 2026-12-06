import asyncio


def pytest_collection_finish(session):
    from harness import MockLLM

    original_chat = MockLLM.chat

    async def delay_final_reply(self, request):
        delay = len(self.script) == 1 and self.script[0].reply is not None
        response = await original_chat(self, request)
        if delay:
            await asyncio.sleep(0.45)
        return response

    MockLLM.chat = delay_final_reply
