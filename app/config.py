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
    b3iq_api_url: str
    b3iq_api_key: str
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

    @property
    def has_explicit_api_key(self) -> bool:
        key = self.b3iq_api_key.strip()
        return bool(key) and key not in {"in-sandbox", "your-b3iq-api-key-here"}

    @property
    def is_in_sandbox(self) -> bool:
        return self.b3iq_api_url.startswith("http://127.0.0.1") and not self.has_explicit_api_key

    @classmethod
    def from_env(cls) -> Settings:
        raw_data_dir = os.getenv("DATA_DIR", "./data").strip() or "./data"
        return cls(
            app_name=APP_NAME,
            app_version=APP_VERSION,
            b3iq_api_url=os.getenv("B3IQ_API_URL", "http://127.0.0.1:7700").strip().rstrip("/"),
            b3iq_api_key=os.getenv("B3IQ_API_KEY", "").strip(),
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
