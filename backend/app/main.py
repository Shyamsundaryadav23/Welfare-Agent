import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import agent_routes, auth, chat_routes, citizens, engine_routes, health, rag_routes, schemes, users, research
from app.core.config import get_settings

log = logging.getLogger("welfare")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Agentic Temporal Reasoning for Welfare Scheme Eligibility",
        version="0.1.0",
        description="Research prototype. Citizen profiles are self-reported and not government-verified; not an official government service.",
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    from app.agents.llm import validate_llm_settings
    for issue in validate_llm_settings(settings):
        log.warning("LLM configuration %s: %s (%s)", issue["severity"], issue["message"], issue["code"])  # never includes secret values

    for r in (health.router, auth.router, users.router, schemes.router, citizens.router, engine_routes.citizens_router,
              engine_routes.eligibility_router, engine_routes.dependency_router, agent_routes.router, chat_routes.router, rag_routes.router, research.router):
        app.include_router(r)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("Unhandled error", exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app


app = create_app()
