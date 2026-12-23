"""Application Insights monitoring (Section 16 of the guide).

If APPLICATIONINSIGHTS_CONNECTION_STRING is set, every HTTP request,
outgoing call to Foundry, agent run and tool call is traced to Application
Insights. Message text is NOT recorded (sensitive data stays off), which
matters for a healthcare app even with synthetic data.
"""
import logging

from app.config import get_settings

log = logging.getLogger("carecompanion")


def setup_telemetry() -> bool:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    conn = get_settings().appinsights_connection_string
    if not conn:
        log.info("Application Insights not configured - telemetry disabled.")
        return False
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(connection_string=conn, logger_name="carecompanion")
        try:
            from agent_framework.observability import enable_instrumentation

            enable_instrumentation(enable_sensitive_data=False)
        except Exception:  # older agent-framework builds
            pass
        log.info("Application Insights telemetry enabled.")
        return True
    except Exception as exc:  # never let monitoring take the app down
        log.warning("Could not enable Application Insights: %s", exc)
        return False
