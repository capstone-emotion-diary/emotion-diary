import os
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from conversation.api import ConversationRuntime, conversation_router
from conversation.config import ConversationSettings
from privacy_memory.api import MemoryRuntime, MemorySettings, memory_router


def create_app(
    settings: MemorySettings | None = None,
    conversation_settings: ConversationSettings | None = None,
) -> FastAPI:
    application = FastAPI(title="Emotion Diary AI Server")
    origins = [
        value.strip()
        for value in os.getenv("AUTH_ALLOWED_ORIGINS", "").split(",")
        if value.strip()
    ]
    for origin in origins:
        url = urlsplit(origin)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.path
            or url.query
            or url.fragment
            or "*" in origin
        ):
            raise ValueError("AUTH_ALLOWED_ORIGINS must list exact HTTP origins")
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )
    runtime = MemoryRuntime(settings or MemorySettings.from_environment())
    application.state.memory_runtime = runtime
    application.include_router(memory_router(runtime))
    conversation_runtime = ConversationRuntime(
        conversation_settings or ConversationSettings.from_environment()
    )
    application.state.conversation_runtime = conversation_runtime
    routes = conversation_router(conversation_runtime)
    application.include_router(routes)
    if conversation_runtime.settings.provider == "bedrock":
        application.include_router(routes, prefix="/bedrock", include_in_schema=False)

    @application.get("/")
    def read_root():
        return {"message": "Welcome to Emotion Diary AI Server"}

    @application.get("/health")
    def health() -> dict[str, str]:
        # 기존 Spring Boot·Compose의 생존 확인 계약을 유지한다.
        return {"status": "UP"}

    return application


app = create_app()
