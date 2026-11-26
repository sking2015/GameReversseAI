from threading import Thread

import pytest

from tests.local_site import FixtureSite


@pytest.fixture
def site():
    with FixtureSite() as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()
