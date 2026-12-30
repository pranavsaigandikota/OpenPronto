FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates python3 curl ripgrep libgomp1 libxcb1 libdbus-1-3 && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://github.com/aaif-goose/goose/releases/download/v1.64.0/goose-x86_64-unknown-linux-gnu.tar.gz | tar xz -C /usr/local/bin
RUN useradd -m user
USER user
WORKDIR /home/user
ENV GOOSE_PROVIDER=ollama OLLAMA_HOST=http://host.docker.internal:11434 GOOSE_MODE=auto GOOSE_DISABLE_KEYRING=1
CMD ["sleep","infinity"]
