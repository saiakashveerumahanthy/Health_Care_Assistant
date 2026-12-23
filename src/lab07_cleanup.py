"""Lab 7 - Delete the cloud objects the labs created.

Run this BEFORE deleting the resource group. It removes:
  * every vector store created by Lab 4 (each full re-run created one)
  * the policy files uploaded into those vector stores
  * the carecompanion-agent (all versions)
"""
import os

from azure.ai.projects import AIProjectClient
from azure.core.exceptions import ResourceNotFoundError
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

load_dotenv()

AGENT_NAME = os.getenv("CARECOMPANION_AGENT_NAME", "carecompanion-agent")
RESOURCE_GROUP = os.getenv("AZURE_RESOURCE_GROUP", "K21-project-rg")

project = AIProjectClient(
    endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
    credential=DefaultAzureCredential(),
)
openai_client = project.get_openai_client()

# 1. Vector stores (and the files inside them) from Lab 4
for store in openai_client.vector_stores.list():
    for f in openai_client.vector_stores.files.list(vector_store_id=store.id):
        try:
            openai_client.files.delete(f.id)
        except Exception:  # file may already be gone
            pass
    print(f"Deleting vector store: {store.name} ({store.id})")
    openai_client.vector_stores.delete(vector_store_id=store.id)
print("Vector stores cleared.")

# 2. The CareCompanion agent (all versions)
try:
    project.agents.delete(agent_name=AGENT_NAME)
    print(f"Deleted agent '{AGENT_NAME}'.")
except ResourceNotFoundError:
    print(f"Agent '{AGENT_NAME}' not found (already deleted).")

print("\nLast step - delete everything else (Foundry, web app, App Insights):")
print(f"  az group delete --name {RESOURCE_GROUP} --yes")
