FROM node:24-bookworm-slim

ENV NODE_ENV=production

RUN apt-get update \
    && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system ren \
    && useradd --system --gid ren --home-dir /app ren \
    && mkdir -p /app /data/auth \
    && chown -R ren:ren /app /data

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts=false \
    && npm cache clean --force
COPY --chown=ren:ren server.mjs ./server.mjs

USER ren
EXPOSE 8771
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["node", "server.mjs"]
