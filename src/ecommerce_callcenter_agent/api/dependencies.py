"""Resolve the lifespan-owned service container, never per-request runtimes."""
from fastapi import Request

from ecommerce_callcenter_agent.api.errors import ApiError
from ecommerce_callcenter_agent.api.services import Services


def get_services(request: Request) -> Services:
    services = getattr(request.app.state, "services", None)
    if services is None:
        raise ApiError(503, "backend_unavailable", "Dịch vụ chưa sẵn sàng.")
    return services
