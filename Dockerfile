FROM gcc:13.3-bookworm AS cpp-builder
WORKDIR /build
COPY cpp_probe/tcp_probe.cpp ./tcp_probe.cpp
RUN g++ -std=c++17 -O2 -Wall -Wextra -Wpedantic tcp_probe.cpp -o tcp_probe

FROM python:3.12-slim AS runtime
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY tests ./tests
COPY --from=cpp-builder /build/tcp_probe ./cpp_probe/tcp_probe

ENV HEALTH_MONITOR_DB=/data/health_monitor.db
ENV HEALTH_MONITOR_PROBE_BIN=/app/cpp_probe/tcp_probe

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]