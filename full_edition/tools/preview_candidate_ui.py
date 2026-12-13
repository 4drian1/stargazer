"""Hold candidate self-test services for visual QA; never start monitoring tasks."""
import importlib.util
import json
from pathlib import Path
import sys
import time

runtime=Path(sys.argv[1]).resolve()
receipt=Path(sys.argv[2]).resolve()
stop=receipt.with_suffix('.stop')
if stop.exists():stop.unlink()
spec=importlib.util.spec_from_file_location('trial_preview_launcher',Path(__file__).with_name('desktop_trial_launcher.py'))
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
launcher.WORK=runtime.parent
launcher.TEMP=runtime.parent/'tmp'
desktop=launcher.Desktop();desktop.runtime=runtime
try:
    url=desktop.start_service('classic',self_test=True)
    receipt.write_text(json.dumps(dict(url=url)),encoding='utf-8')
    deadline=time.monotonic()+90
    while time.monotonic()<deadline and not stop.exists():time.sleep(.5)
finally:
    desktop.close()
