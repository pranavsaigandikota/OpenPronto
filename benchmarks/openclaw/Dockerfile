FROM node:24-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates python3 curl && rm -rf /var/lib/apt/lists/*
RUN npm install -g openclaw@2026.12.24
USER node
WORKDIR /home/node
CMD ["sleep","infinity"]
