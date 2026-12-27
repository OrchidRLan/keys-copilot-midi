import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from test_midi import ROUTES, Backend

from keys_midi.engine import Engine
from keys_midi.server import monitor


@pytest.mark.parametrize("allowed", [False, True])
def test_browser_can_only_switch_configured_routes_with_opt_in(allowed):
    e = Engine(routes=ROUTES, midi=Backend())
    e.source = "Controller"
    with monitor(e, 0, allowed) as http:
        t = Thread(target=http.serve_forever, daemon=True)
        t.start()
        url = f"http://127.0.0.1:{http.server_port}"

        def select(name, origin=url):
            req = Request(
                url + "/sound",
                data=json.dumps(name).encode(),
                headers={"Origin": origin, "Content-Type": "application/json"},
            )
            with urlopen(req, timeout=3) as response:
                return response.status

        try:
            with urlopen(url + "/sounds", timeout=3) as response:
                assert json.load(response) == (list(ROUTES) if allowed else [])
            with pytest.raises(HTTPError) as error:
                select("flute", "http://example.com")
            assert error.value.code == 403
            if allowed:
                assert select("flute") == 204
                assert e.route == "flute"
                with pytest.raises(HTTPError) as error:
                    select("arbitrary output")
                assert error.value.code == 400 and e.route == "flute"
                assert select("monitor") == 204
                assert e.midi.ports["Virtual"].closed
            else:
                with pytest.raises(HTTPError) as error:
                    select("flute")
                assert error.value.code == 403
            assert e.route == "monitor"
        finally:
            http.shutdown()
            t.join()
