FROM node:24-bookworm-slim
WORKDIR /app/frontend
ENV NEXT_TELEMETRY_DISABLED=1 API_INTERNAL_URL=http://api:8000
COPY package*.json .
RUN npm ci --no-fund --no-audit
COPY . .
RUN npm run build
CMD ["node","node_modules/next/dist/bin/next","start","-H","0.0.0.0"]
