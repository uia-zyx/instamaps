FROM python:3.10-slim

WORKDIR /app

RUN pip install --no-cache-dir   flask   torchvision  torch  transformers accelerate  qwen-vl-utils
RUN pip install bitsandbytes

COPY app.py .

EXPOSE 5000

CMD ["python", "app.py"]