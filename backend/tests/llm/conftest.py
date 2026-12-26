import pytest

from tests.llm.fake import FakeLlm


@pytest.fixture
def fake_llm():
    servers = []

    def start(*replies):
        servers.append(FakeLlm(*replies))
        return servers[-1]

    yield start
    for server in servers:
        server.close()
