# 192.168.1.85 远程沙箱示例

这些文件是从实际部署整理出的模板，配合
[../../sandbox-volume-sharing.md](../../sandbox-volume-sharing.md) 使用。
所有密钥都是占位符，不要直接把真实值提交仓库。

## 文件对应关系

| 文件 | 放到服务器上的位置 | 说明 |
| --- | --- | --- |
| `opensandbox-config.toml.example` | `/home/asd/agent-platform-sandbox/config.toml` | server 配置；重点看 `[storage] allowed_host_paths` |
| `docker-compose.yml` | `/home/asd/agent-platform-sandbox/docker-compose.yml` | 启动 `opensandbox-server` |
| `nfs-exports.example` | 追加到 `/etc/exports` | 两个 NFS 导出 |
| `setup-nfs.sh` | 服务器任意位置（用 root 执行） | 建目录、迁移旧卷、配置导出 |

沙箱镜像构建文件不在这里重复，使用仓库根目录的
[`docker/sandbox.Dockerfile`](../../../../docker/sandbox.Dockerfile)。

## 执行顺序

```bash
# 0) 把示例文件传到服务器（在仓库根目录执行）
ssh asd@192.168.1.85 'mkdir -p ~/agent-platform-sandbox'
scp docs/operations/examples/remote-sandbox-85/{opensandbox-config.toml.example,docker-compose.yml,nfs-exports.example,setup-nfs.sh} \
  asd@192.168.1.85:~/agent-platform-sandbox/

ssh asd@192.168.1.85
cd ~/agent-platform-sandbox

# 1) 复制配置，生成 API Key，替换占位符
cp opensandbox-config.toml.example config.toml
KEY=$(openssl rand -hex 32)
sed -i "s/<OPEN-SANDBOX-API-KEY>/${KEY}/" config.toml
sed -i "s/<SANDBOX_HOST_IP>/192.168.1.85/g" config.toml
sed -i "s#<SANDBOX_DATA_ROOT>#/home/asd/agent-platform-data#" config.toml
chmod 600 config.toml

# 2) 启动 server
docker compose up -d
curl -sS http://192.168.1.85:8090/health

# 3) 构建沙箱镜像（仓库根目录的 Dockerfile）
cd /path/to/repo
scp docker/sandbox.Dockerfile asd@192.168.1.85:~/agent-platform-sandbox/
ssh asd@192.168.1.85 'cd ~/agent-platform-sandbox && docker build -f sandbox.Dockerfile -t agent-platform-sandbox:latest .'

# 4) 在服务器上建 NFS 导出（需要 root）
scp setup-nfs.sh asd@192.168.1.85:/tmp/
ssh asd@192.168.1.85 'sudo DATA_ROOT=/home/asd/agent-platform-data CLIENT_CIDR=192.168.0.0/16 bash /tmp/setup-nfs.sh'

# 5) backend 侧按 sandbox-volume-sharing.md 配置 .env 和 docker-compose.nfs.yml
```

## 安全提醒

- `config.toml` 权限 600，不提交真实 `api_key`；
- 8090 与 40000-60000 只对内网/backend 机器开放；
- `allowed_host_paths` 只放工作区根目录；
- NFS 导出只给内网网段，防火墙限制 2049/111；
- `opensandbox-server` 挂载 `docker.sock`，等同宿主 root。
