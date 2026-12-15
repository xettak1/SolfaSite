FROM ubuntu:24.04

ARG AUDIVERIS_VERSION=5.11.0
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_NO_SYNC=1 \
    PATH="/app/.venv/bin:/usr/local/bin:/usr/bin:/bin"

WORKDIR /app

# Audiveris' official Linux package includes its supported Java runtime. Keep
# the version pinned so a rebuild does not silently change OMR behavior.
# The outer retry loop is deliberate: this network drops DNS/connections to the
# Ubuntu mirrors intermittently, and fully downloaded .debs stay in apt's cache
# between attempts, so each retry resumes rather than restarting from zero.
# Kept in its own layer so one failed later step does not discard the apt work.
RUN set -eux; \
    n=0; until apt-get -o Acquire::Retries=10 update \
         && apt-get install --yes -o Acquire::Retries=10 --no-install-recommends \
            ca-certificates curl libgtk-3-0t64 tesseract-ocr tzdata; do \
        n=$((n + 1)); \
        if [ "$n" -ge 8 ]; then \
            echo 'apt install failed after repeated attempts' >&2; exit 100; \
        fi; \
        echo "apt attempt $n failed; resuming" >&2; sleep 30; \
    done

COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /uvx /usr/local/bin/

# Python itself comes from uv (an official standalone build), so the app can run the
# newest Python rather than the one Ubuntu ships. Pinned to a minor version; retried
# because this network drops downloads. Its own layer, so it is fetched once.
ENV UV_PYTHON=3.15 \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PYTHON_PREFERENCE=only-managed
RUN set -eux; \
    n=0; until uv python install 3.15; do \
        n=$((n + 1)); \
        if [ "$n" -ge 8 ]; then echo 'Python download failed after repeated attempts' >&2; exit 100; fi; \
        echo "Python download attempt $n failed; retrying" >&2; sleep 20; \
    done; \
    chmod -R a+rX /opt/python

# .build-cache/ (gitignored) carries the pinned Audiveris .deb fetched on the
# host when the build network is unreliable; clean checkouts (CI) fall back to
# a direct curl download.
COPY . /app
RUN set -eux; \
    if [ -f "/app/.build-cache/Audiveris-${AUDIVERIS_VERSION}-ubuntu24.04-x86_64.deb" ]; then \
        cp "/app/.build-cache/Audiveris-${AUDIVERIS_VERSION}-ubuntu24.04-x86_64.deb" /tmp/audiveris.deb; \
    else \
        curl --fail --location --retry 10 --retry-delay 10 \
            "https://github.com/Audiveris/audiveris/releases/download/${AUDIVERIS_VERSION}/Audiveris-${AUDIVERIS_VERSION}-ubuntu24.04-x86_64.deb" \
            --output /tmp/audiveris.deb; \
    fi; \
    mkdir -p /root/.local/share/applications /usr/local/share/applications \
        /usr/share/applications /usr/share/desktop-directories /etc/xdg/menus/applications-merged \
        /usr/share/mime/packages /usr/local/share/mime/packages /usr/share/mime \
        /usr/share/icons/hicolor/16x16/apps /usr/share/icons/hicolor/32x32/apps \
        /usr/share/icons/hicolor/48x48/apps /usr/share/icons/hicolor/64x64/apps \
        /usr/share/icons/hicolor/128x128/apps /usr/share/icons/hicolor/256x256/apps; \
    n=0; until apt-get install --yes -o Acquire::Retries=10 --no-install-recommends /tmp/audiveris.deb; do \
        n=$((n + 1)); \
        if [ "$n" -ge 8 ]; then \
            echo 'Audiveris install failed after repeated attempts' >&2; exit 100; \
        fi; \
        echo "Audiveris install attempt $n failed; resuming" >&2; sleep 30; \
        apt-get -o Acquire::Retries=10 update || true; \
    done; \
    rm -rf /tmp/audiveris.deb /app/.build-cache; \
    rm -rf /var/lib/apt/lists/*

RUN uv sync --no-dev --no-install-project \
    && mkdir -p /app/data/uploads /app/.config/AudiverisLtd/audiveris \
    && chown -R 10001:0 /app

ENV AUDIVERIS_EXECUTABLE=/opt/audiveris/bin/Audiveris \
    XDG_CONFIG_HOME=/app/.config \
    HOME=/app \
    PYTHONPATH=/app
USER 10001:0

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" || exit 1

CMD ["uv", "run", "--no-sync", "uvicorn", "--app-dir", "services/api", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
