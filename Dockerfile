# Multi-platform Dockerfile for KrshiBandhu
# Compatible with Hugging Face Spaces (UID 1000, port 7860), Docker Compose, Render, Railway & Raspberry Pi
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    HOST=0.0.0.0 \
    NO_BROWSER=true

# Install system audio, video, and OpenGL dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    libasound2 \
    libsm6 \
    libxext6 \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user with UID 1000 (required by Hugging Face Spaces)
RUN useradd -m -u 1000 user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH

WORKDIR $HOME/app

# Install PyTorch CPU build first (avoids 4GB+ CUDA binaries)
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu

# Install application dependencies
COPY --chown=user:user requirements-local.txt .
RUN pip install --no-cache-dir -r requirements-local.txt

# Copy application source code with UID 1000 ownership
COPY --chown=user:user . .

# Switch to non-root user and pre-cache YOLO-World + CLIP weights into the image
USER user
RUN mkdir -p data/models data/snapshots && \
    curl -fL https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8s-worldv2.pt -o data/models/yolov8s-worldv2.pt && \
    python -c "from app.detector import Detector; Detector().warmup()"

EXPOSE 7860 8000

# Launch KrshiBandhu bound to all interfaces (uses $PORT: 7860 on HF Spaces, 8000 in docker-compose)
CMD ["python", "run.py", "--host", "0.0.0.0"]
