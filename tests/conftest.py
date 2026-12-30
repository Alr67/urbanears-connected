import pytest
from aiohttp.test_utils import TestServer
from fake_speaker import FakeSpeaker

from urbanears_connected import Speaker


@pytest.fixture
def fake():
    return FakeSpeaker()


@pytest.fixture
async def server(fake):
    server = TestServer(fake.app(), host="127.0.0.1")
    await server.start_server()
    yield server
    await server.close()


@pytest.fixture
async def speaker(server):
    async with Speaker("127.0.0.1", port=server.port, cast_port=server.port, timeout=2) as speaker:
        yield speaker
