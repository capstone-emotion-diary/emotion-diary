# AI 서버

Python 3.11 + FastAPI를 사용합니다. ai 폴더에서 가상환경을 만든 후 실행합니다.

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m uvicorn main:app --reload
```

개발 규칙 검사:

```bash
ruff check .
ruff format --check .
```

모델 가중치와 학습 데이터는 Git에 올리지 않습니다.
감정 분류용 KoBERT와 RAG 검색용 임베딩 모델은 구분합니다.
