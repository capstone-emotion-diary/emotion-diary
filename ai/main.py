from fastapi import FastAPI

app = FastAPI(title="Emotion Diary AI Server")


@app.get("/")
def read_root():
    return {"message": "Welcome to Emotion Diary AI Server"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP"}
