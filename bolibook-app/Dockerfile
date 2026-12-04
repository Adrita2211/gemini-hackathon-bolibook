FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY frontend ./frontend
# fail the build, not the first voice session, if either voice engine cannot be imported
RUN python -c "import backend.agent, backend.adk_bridge"
RUN useradd --create-home appuser
USER appuser
# one worker: the working copy of the ledger lives in this process
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
