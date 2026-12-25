# InvoicePilot - Hugging Face Spaces (Docker SDK) / any Docker host. Listens on 7860.
# Secrets (GROQ_API_KEY, GEMINI_API_KEY, GMAIL_ADDRESS, BREVO_API_KEY) are injected at runtime as Space secrets, never baked in.

FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npx vite build

FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HOME=/home/user DOCTR_CACHE_DIR=/home/user/.cache/doctr OMP_NUM_THREADS=2 \
    RUNTIME_DIR=/home/user/app/data/runtime EMAIL_MODE=auto \
    CACHE_DIR=/home/user/app/.cache LLM_CACHE_FIRST=1
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
WORKDIR /home/user/app
COPY requirements.txt .
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
COPY --chown=user app ./app
COPY --chown=user data/master ./data/master
COPY --chown=user data/demo ./data/demo
COPY --chown=user results ./results
COPY --chown=user docs ./docs
COPY --from=ui --chown=user /ui/dist ./frontend/dist
# recorded demo fixtures (LLM answers + scan reads) -> the 16 demo cases replay without spending free-tier quota;
# any other upload is read live. Created as root, then the app dir (incl. the runtime + cache dirs it writes to) goes to the user.
RUN mkdir -p .cache data/runtime/uploads && cp -r data/demo/fixtures/llm .cache/llm && cp -r data/demo/fixtures/scan .cache/scan && \
    chown -R user:user /home/user/app
USER user
# pre-download OCR weights so the first request is not slow
RUN python -c "from doctr.models import ocr_predictor; ocr_predictor(pretrained=True)" && \
    python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR()"
EXPOSE 7860
CMD ["python", "-m", "uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "7860", "--workers", "1"]
