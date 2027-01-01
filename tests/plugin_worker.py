"""Launch only the disposable workers written inline in the plugin protocol tests."""

from child_process import child_interpreter
from backend.plugin_sandbox.runtime import WORKER_PATH


def local_test_worker(**kwargs):
    package = kwargs["package_dir"]
    storage = kwargs["storage_dir"]
    return [
        child_interpreter(), "-s", "-u", str(WORKER_PATH),
        "--package", str(package), "--storage", str(storage),
    ]
