#!/usr/bin/env bash
# Usage: bash start.sh            everything on this computer
#        bash start.sh --docker   bot and web search in Docker, Ollama on this computer
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

if ! command -v uv >/dev/null 2>&1; then
    echo "Required command not found: uv" >&2
    exit 1
fi

case "${1:-}" in
    "") exec uv run --locked --no-dev teleqwen ;;
    --docker) exec uv run --locked --no-dev teleqwen-docker ;;
    *) echo "Usage: bash start.sh [--docker]" >&2; exit 1 ;;
esac
