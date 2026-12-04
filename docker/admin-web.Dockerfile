# 管理端镜像：Node 构建静态文件，nginx 托管并把 API 反向代理给 backend。
#
# 管理端 vite base 是 /admin/，所以静态文件放在 nginx 的 /admin 目录下。
FROM node:22-alpine AS build

WORKDIR /app

RUN npm install -g pnpm@10

COPY admin-web/package.json admin-web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY admin-web/ ./
RUN pnpm build

FROM nginx:1.27-alpine AS runtime

COPY docker/nginx/websocket.conf /etc/nginx/conf.d/00-websocket.conf
COPY docker/nginx/api-proxy.conf /etc/nginx/snippets/api-proxy.conf
COPY docker/nginx/admin-web.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html/admin

EXPOSE 80
