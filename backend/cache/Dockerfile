FROM node:22-bookworm-slim
WORKDIR /app
COPY sharded-api.mjs place-search.mjs runtime-data.json ./
COPY metadata ./metadata
COPY shapes ./shapes
COPY stop-index ./stop-index
COPY place-index ./place-index
ENV HOST=0.0.0.0 PORT=10000
USER node
EXPOSE 10000
CMD ["node","--max-old-space-size=256","sharded-api.mjs"]
