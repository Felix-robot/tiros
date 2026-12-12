FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /service
RUN pip install "fastapi==0.141.1" "uvicorn[standard]==0.38.0" "pydantic==2.13.5"
COPY main.py /service/main.py
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]

FROM runtime AS bge

# CPU wheels keep the optional BGE image independent from CUDA. Model weights
# are mounted/cached at runtime and are not baked into the application image.
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.9.1" \
    && pip install "transformers>=4.44.2,<5" "FlagEmbedding==1.3.5"
