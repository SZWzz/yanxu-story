from __future__ import annotations

import threading
from types import SimpleNamespace


class _Process:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


def test_stop_all_stops_every_started_plugin_process():
    from backend.plugins import PluginManager

    manager = PluginManager.__new__(PluginManager)
    manager._lock = threading.RLock()
    active = SimpleNamespace(process=_Process())
    idle = SimpleNamespace(process=None)
    manager._plugins = {"active": active, "idle": idle}

    manager.stop_all()

    assert active.process is None
    assert idle.process is None
