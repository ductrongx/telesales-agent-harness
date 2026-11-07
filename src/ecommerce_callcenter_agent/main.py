from __future__ import annotations

import logging

import uvicorn

from ecommerce_callcenter_agent.api.settings import Settings


logger = logging.getLogger(__name__)


def main() -> None:
    try:
        settings = Settings.from_env()
    except Exception:
        logger.error("Invalid API startup configuration.")
        raise SystemExit(2) from None

    uvicorn.run(
        "ecommerce_callcenter_agent.api.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        workers=1,
        access_log=False,
        reload=False,
    )


if __name__ == "__main__":
    main()
