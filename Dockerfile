FROM python:3.12-slim
WORKDIR /srv

# Python runtime settings
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1
ENV PYTHONPATH="/srv:/srv/app/gen"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY proto proto
COPY app app
COPY security security
RUN python -m grpc_tools.protoc -I proto --python_out=app/gen --grpc_python_out=app/gen proto/sqlagent.proto
RUN useradd -r app && chown -R app /srv
USER app
EXPOSE 50051 9100
CMD ["python", "-m", "app.server"]