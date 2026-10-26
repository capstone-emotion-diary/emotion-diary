from fastapi import FastAPI

from conversation.api import ConversationRuntime, conversation_router
from conversation.config import ConversationSettings
from privacy_memory.api import MemoryRuntime, MemorySettings, memory_router


def create_app(
    settings: MemorySettings | None = None,
    conversation_settings: ConversationSettings | None = None,
) -> FastAPI:
    application = FastAPI(title="Emotion Diary AI Server")
    runtime = MemoryRuntime(settings or MemorySettings.from_environment())
    application.state.memory_runtime = runtime
    application.include_router(memory_router(runtime))
    conversation_runtime = ConversationRuntime(
        conversation_settings or ConversationSettings.from_environment()
    )
    application.state.conversation_runtime = conversation_runtime
    application.include_router(conversation_router(conversation_runtime))

    @application.get("/")
    def read_root():
        return {"message": "Welcome to Emotion Diary AI Server"}

    @application.get("/health")
    def health() -> dict[str, str]:
        # 기존 Spring Boot·Compose의 생존 확인 계약을 유지한다.
        return {"status": "UP"}

    return application


app = create_app()
