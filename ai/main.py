from fastapi import FastAPI

from privacy_memory.api import MemoryRuntime, MemorySettings, memory_router


def create_app(settings: MemorySettings | None = None) -> FastAPI:
    application = FastAPI(title="Emotion Diary AI Server")
    runtime = MemoryRuntime(settings or MemorySettings.from_environment())
    application.state.memory_runtime = runtime
    application.include_router(memory_router(runtime))

    @application.get("/")
    def read_root():
        return {"message": "Welcome to Emotion Diary AI Server"}

    @application.get("/health")
    def health() -> dict[str, str]:
        # 기존 Spring Boot·Compose의 생존 확인 계약을 유지한다.
        return {"status": "UP"}

    return application


app = create_app()
