"""One place that creates (and reuses) every Azure client the app needs.

Authentication - no keys in the code:
  * On Azure App Service the app uses its own managed identity.
  * On Vercel it uses a service principal from the AZURE_TENANT_ID,
    AZURE_CLIENT_ID and AZURE_CLIENT_SECRET environment variables.
  * On your machine it uses your `az login` session, exactly like the labs.
"""
from functools import lru_cache

from azure.ai.projects import AIProjectClient
from azure.identity import AzureCliCredential, EnvironmentCredential, ManagedIdentityCredential

from app.config import get_settings


@lru_cache
def get_credential():
    if get_settings().running_on_azure:
        return ManagedIdentityCredential()
    if get_settings().running_on_vercel:
        return EnvironmentCredential()
    return AzureCliCredential()


@lru_cache
def get_project_client() -> AIProjectClient:
    return AIProjectClient(
        endpoint=get_settings().project_endpoint,
        credential=get_credential(),
    )


@lru_cache
def get_openai_client():
    """OpenAI-compatible client routed through the Foundry project (Lab 1)."""
    return get_project_client().get_openai_client()


def make_chat_client():
    """Agent Framework chat client, as used in Labs 3, 6 and 7."""
    from agent_framework.foundry import FoundryChatClient

    s = get_settings()
    return FoundryChatClient(
        project_endpoint=s.project_endpoint,
        model=s.model_deployment,
        credential=get_credential(),
    )


@lru_cache
def get_content_understanding_client():
    """Content Understanding client (Lab 5) - uses the RESOURCE endpoint."""
    from azure.ai.contentunderstanding import ContentUnderstandingClient

    return ContentUnderstandingClient(
        endpoint=get_settings().resource_endpoint,
        credential=get_credential(),
    )
