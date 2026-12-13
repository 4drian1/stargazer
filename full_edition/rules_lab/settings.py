"""Runtime directories and legacy dependency locations, resolved once at startup."""
from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    root: Path
    data_dir: Path
    state_dir: Path
    cache_dir: Path
    models_dir: Path
    config_dir: Path
    desktop_dir: Path
    port: int
    external: bool

    @classmethod
    def load(cls):
        root = Path(__file__).resolve().parents[1]
        project = root.parents[1]
        def directory(name, default):
            return Path(os.environ.get(name) or default).expanduser().resolve()
        external = bool(os.environ.get('STARGAZER_STATE_DIR'))
        state = directory('STARGAZER_STATE_DIR', os.environ.get('RULES_LAB_STATE_DIR') or root/'run/state')
        return cls(root, directory('STARGAZER_DATA_DIR', os.environ.get('RULES_LAB_SNAPSHOT_DIR') or root/'snapshot'),
                   state, directory('STARGAZER_CACHE_DIR', state/'cache' if external else root/'run/cache'),
                   directory('STARGAZER_MODELS_DIR', project/'stargazer_ml'),
                   directory('STARGAZER_CONFIG_DIR', state/'config' if external else root/'data'),
                   directory('STARGAZER_DESKTOP_DIR', project/'stargazer_desktop'),
                   int(os.environ.get('STARGAZER_PORT', '17891')), external)


SETTINGS = Settings.load()


def legacy_dependencies():
    """Compatibility bootstrap for packaged readers and frozen model dependencies."""
    import sys
    # Legacy readers also import this name lazily inside assistant workers.
    from full.vendor import golden_ladder_v3
    sys.modules.setdefault('golden_ladder_v3', golden_ladder_v3)
    for path in (SETTINGS.desktop_dir, SETTINGS.models_dir/'v5_hybrid/risk_r0_v1',
                 SETTINGS.models_dir/'v5_hybrid/green_common_profile'):
        if str(path) not in sys.path:
            sys.path.append(str(path))
