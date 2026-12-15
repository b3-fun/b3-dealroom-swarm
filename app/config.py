from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "b3-dealroom-swarm"
APP_VERSION = "1.0.0"


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_version: str
    b3iq_model: str
    data_dir: Path
    demo_mode: bool
    sandbox_id: str | None
    request_timeout_s: float
    sandbox_timeout_s: int

    @property
    def db_path(self) -> Path:
        return self.data_dir / "dealroom.db"

    @property
    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"

    @classmethod
    def from_env(cls) -> Settings:
        raw_data_dir = os.getenv("DATA_DIR", "./data").strip() or "./data"
        return cls(
            app_name=APP_NAME,
            app_version=APP_VERSION,
            b3iq_model=os.getenv("B3IQ_MODEL", "b3os/default").strip() or "b3os/default",
            data_dir=Path(raw_data_dir),
            demo_mode=_parse_bool(os.getenv("DEMO_MODE"), default=False),
            sandbox_id=(
                os.getenv("B3IQ_SANDBOX_ID")
                or os.getenv("B3OS_SANDBOX_ID")
                or None
            ),
            request_timeout_s=float(os.getenv("B3IQ_TIMEOUT_S", "65")),
            sandbox_timeout_s=int(os.getenv("QUANT_SANDBOX_TIMEOUT_S", "120")),
        )
