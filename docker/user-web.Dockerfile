# 用户端镜像：Node 构建静态文件，nginx 托管并把 API 反向代理给 backend。
FROM node:22-alpine AS build

WORKDIR /app

RUN npm install -g pnpm@10

COPY user-web/package.json user-web/pnpm-lock.yaml ./
# pnpm 在 install 阶段就要应用 patchedDependencies，补丁目录必须先到位。
COPY user-web/patches ./patches
RUN pnpm install --frozen-lockfile

COPY user-web/ ./
RUN pnpm build

FROM nginx:1.27-alpine AS runtime

COPY docker/nginx/websocket.conf /etc/nginx/conf.d/00-websocket.conf
COPY docker/nginx/api-proxy.conf /etc/nginx/snippets/api-proxy.conf
COPY docker/nginx/user-web.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
