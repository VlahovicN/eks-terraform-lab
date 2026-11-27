# Image for the app2 SQS consumer.
# Build:  docker build -t app2-consumer apps/app2-consumer
# Run:    see the README of this repo ("Running the consumer locally")

# Base image: official Python on Debian "slim" (small, but still has what pip needs).
# Pin a version so the build does not change under you when "latest" moves.
FROM python:3.13-slim

# PYTHONUNBUFFERED: print logs immediately instead of buffering (so `kubectl logs` is live).
# PYTHONDONTWRITEBYTECODE: do not write .pyc files into the image.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Copy ONLY the dependency list first and install it. Docker caches every layer, so as long as
# requirements.txt does not change, this slow step is skipped on later builds even when the
# code changes. (This is why COPY of the code comes after, not before.)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY consumer.py .

# Do not run as root. A NUMERIC user id is used so Kubernetes can verify the user is
# non-root (securityContext.runAsNonRoot cannot check a user given only by name).
RUN useradd --system --uid 10001 --no-create-home app
USER 10001

# Exec form (a JSON list), not a shell string: python becomes PID 1 and receives SIGTERM
# directly from Kubernetes, which is what lets consumer.py finish its message and stop cleanly.
CMD ["python", "consumer.py"]
