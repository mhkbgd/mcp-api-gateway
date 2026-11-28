"""Optional OpenTelemetry export to Application Insights (install the `otel` extra)."""

from __future__ import annotations

import logging

from mcp_gateway.config.models import OtelConfig
from mcp_gateway.secrets.base import SecretProvider

log = logging.getLogger(__name__)


async def setup_otel(cfg: OtelConfig, secrets: SecretProvider) -> None:
    if not cfg.connection_string:
        log.warning("audit.otel.enabled is true but no connection_string is configured")
        return
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
    except ImportError:
        log.warning("azure-monitor-opentelemetry is not installed; install mcp-gateway[otel]")
        return
    configure_azure_monitor(connection_string=await secrets.get(cfg.connection_string), logger_name="mcp_gateway")
    log.info("OpenTelemetry export to Application Insights enabled")
