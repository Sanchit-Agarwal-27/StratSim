FROM python:3.12-slim

# Non-root user compatible with Hugging Face Spaces (UID 1000) & Render
RUN useradd -m -u 1000 user
WORKDIR /app

COPY --chown=user:user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user:user . .
RUN mkdir -p /app/data/cache && chown -R user:user /app/data

USER user
ENV PYTHONPATH=/app/src
ENV PYTHONUNBUFFERED=1

EXPOSE 7860
CMD ["sh", "-c", "uvicorn quant_sandbox.api:app --host 0.0.0.0 --port ${PORT:-7860}"]
