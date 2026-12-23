"""Settings, read once from environment variables (or the local .env file).

Locally the values come from .env. On Azure App Service and Vercel they come
from Settings > Environment variables, so no secrets ever live in the code.
"""
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

load_dotenv(PROJECT_ROOT / ".env")  # no-op on App Service (no .env there)


@dataclass(frozen=True)
class Settings:
    project_endpoint: str
    resource_endpoint: str
    model_deployment: str
    agent_name: str
    appinsights_connection_string: str
    running_on_azure: bool
    running_on_vercel: bool = False
    app_password: str = ""
    max_message_chars: int = 2000
    max_upload_bytes: int = 5 * 1024 * 1024  # 5 MB
    rate_limit_per_minute: int = 30

    @property
    def is_configured(self) -> bool:
        """True once real Foundry endpoints have been pasted in."""
        return bool(self.project_endpoint) and "<your-" not in self.project_endpoint


@lru_cache
def get_settings() -> Settings:
    return Settings(
        project_endpoint=os.getenv("FOUNDRY_PROJECT_ENDPOINT", "").strip(),
        resource_endpoint=os.getenv("FOUNDRY_RESOURCE_ENDPOINT", "").strip(),
        model_deployment=os.getenv("FOUNDRY_MODEL_DEPLOYMENT_NAME", "gpt-5-mini").strip(),
        agent_name=os.getenv("CARECOMPANION_AGENT_NAME", "carecompanion-agent").strip(),
        appinsights_connection_string=os.getenv(
            "APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip(),
        # App Service always sets WEBSITE_SITE_NAME
        running_on_azure=bool(os.getenv("WEBSITE_SITE_NAME")),
        # Vercel always sets VERCEL=1
        running_on_vercel=bool(os.getenv("VERCEL")),
        app_password=os.getenv("APP_PASSWORD", "").strip(),
    )
