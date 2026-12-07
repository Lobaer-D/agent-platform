# 存储与数据卷

> 记录时间：2026-12-04
> 适用版本：`agent-platform`（Docker Compose 部署）

## 1. 现状核实

### 1.1 Compose 中声明的卷

`docker-compose.yml`：

```yaml
services:
  backend:
    volumes:
      - backend_data:/app/data

  postgres:
    volumes:
      - pgdata:/var/lib/postgresql/data

  redis:
    volumes:
      - redisdata:/data

volumes:
  pgdata:
  redisdata:
  backend_data:
    name: agent-platform-backend-data
```

### 1.2 运行中的实际挂载

```text
$ docker inspect agent-platform-backend-1 \
    --format '{{range .Mounts}}{{.Type}} | {{.Name}} | {{.Source}} -> {{.Destination}}{{"\n"}}{{end}}'

volume | agent-platform-backend-data |
  /var/lib/docker/volumes/agent-platform-backend-data/_data -> /app/data
```

```text
$ docker volume inspect agent-platform-backend-data \
    --format '{{.Name}} driver={{.Driver}} mountpoint={{.Mountpoint}}'

agent-platform-backend-data driver=local
  mountpoint=/var/lib/docker/volumes/agent-platform-backend-data/_data
```

> 2026-12-07 起卷名改为 `agent-platform-backend-data`（OpenSandbox PVC 不接受下划线）；
> 旧卷 `agent-platform_backend_data` 需按 §3.4 迁移。上面的命令已按新卷名给出。

结论：

- 后端 `/app/data` **已经是宿主机侧的命名数据卷**，不在容器可写层。
- 重建镜像、`docker compose up -d --force-recreate`、升级容器都不会丢数据；
  只有 `docker compose down -v` 会删除卷。卷名在 2026-12-07 变更，旧卷需按 §3.4 迁移。
- Docker Desktop for Windows 下，卷实际位于 WSL2 虚拟机内的
  `/var/lib/docker/volumes`，由 Docker Desktop 的虚拟磁盘承载。
- 当前用量（2026-12-04）：`/app/data` 约 20MB，其中 `workspaces` 约 18MB；
  `backend_data` 卷约 19.6MB，`pgdata` 卷约 190MB。
- 后端容器以 root（uid 0）运行，使用宿主机 bind mount 时要注意属主/权限。

### 1.3 工作区目录结构

工作区按“用户 → 空间/临时会话”两级落盘：

```text
/app/data/workspaces/
├── <user_id>/
│   ├── <space_id>/              # 用户自建空间，空间内所有会话共享
│   │   ├── skills/
│   │   ├── sessions/<session_id>/
│   │   └── ...用户文件与产物
│   └── _default/
│       └── <session_id>/        # 临时会话，各自独立
```

用户与智能体、空间的归属关系由数据库维护（`platform_spaces.user_id / agent_id`、
会话的 `config.workspace_id`），目录只需是 `(用户, workspace_id)` 的确定性映射，
不需要在路径中再嵌入智能体或会话层级。

## 2. 命名卷与宿主机路径挂载的取舍

| 维度 | 命名数据卷（现状） | 宿主机 bind mount |
| --- | --- | --- |
| 数据安全 | 容器重建不丢 | 容器重建不丢 |
| 查看/备份 | 需要 `docker run`、`docker cp` 导出 | 可直接 `rsync`、压缩、快照 |
| 指定磁盘/扩容 | 受 Docker Desktop 虚拟磁盘限制 | 可放到独立数据盘 |
| 迁移机器 | 需要 export/import | 拷目录即可 |
| Windows 性能 | 好（WSL2 ext4） | 大量小文件可能明显变慢 |
| 权限 | Docker 管理 | 需自行处理属主/权限 |

## 3. 建议

### 3.1 开发环境（Windows + Docker Desktop）

保持命名卷，性能最好、维护成本最低。补充：

- 定期备份 workspaces 与 Postgres；
- 用 `docker system df -v` 或宿主机磁盘监控关注 Docker 虚拟磁盘增长。

### 3.2 正式部署（Linux 服务器）

改为宿主机指定目录，放在独立数据盘上：

```text
/srv/agent-platform/
├── data/        -> /app/data
├── pgdata/      -> /var/lib/postgresql/data
└── redisdata/   -> /data
```

建议用 override 文件，保持默认 compose 不变：

```yaml
# docker-compose.host-data.yml
services:
  backend:
    volumes:
      - type: bind
        source: ${BACKEND_DATA_DIR:?set BACKEND_DATA_DIR}
        target: /app/data

  postgres:
    volumes:
      - type: bind
        source: ${PGDATA_DIR:?set PGDATA_DIR}
        target: /var/lib/postgresql/data
```

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.host-data.yml \
  up -d
```

从现有命名卷迁移到宿主机目录：

```bash
# 1. 停掉后端，避免写入
docker compose stop backend

# 2. 建好宿主机目录并复制数据
mkdir -p /srv/agent-platform/data
docker run --rm \
  -v agent-platform-backend-data:/from \
  -v /srv/agent-platform/data:/to \
  alpine sh -c 'cp -a /from/. /to/'

# 3. 用 override 配置重新启动
docker compose -f docker-compose.yml -f docker-compose.host-data.yml up -d
```

生产环境建议后端以非 root 用户运行，并让数据目录属主与该 UID 一致。

### 3.3 将 workspaces 单独挂载（推荐）

`/app/data` 中真正持续增长的是 `workspaces/`；`qdrant/`、`preset-skills/`、
`market-skills/` 相对固定。可单独挂载：

```yaml
services:
  backend:
    volumes:
      - backend_data:/app/data
      - backend_workspaces:/app/data/workspaces

volumes:
  backend_data:
  backend_workspaces:
```

收益：

- workspaces 可放到大容量盘，单独扩容；
- 备份策略可分开（空间文件做增量/快照，配置数据做全量）；
- 清理、统计、配额更容易。

注意：新建的 `backend_workspaces` 初始为空，需要先把原卷里的
`workspaces/` 内容迁过去。sandbox pvc 模式下需把 `SANDBOX_VOLUME_NAME`
指向该 workspaces 卷，并把 `SANDBOX_VOLUME_WORKSPACES_SUBPATH` 置空。

### 3.4 监控与备份

- 磁盘告警：宿主机 `df` 加告警；Docker Desktop 场景监控 WSL 虚拟磁盘。
- Postgres：用 `pg_dump` 备份，不要只拷数据目录。
- workspaces：`rsync` 增量或存储快照。
- 命名卷导出：

  ```bash
  docker run --rm \
    -v agent-platform-backend-data:/data \
    -v <备份目录>:/backup \
    alpine tar czf /backup/backend-data.tgz -C /data .
  ```

旧卷迁移（卷名从 `agent-platform_backend_data` 改为
`agent-platform-backend-data`）：

```bash
docker compose stop backend
docker volume create agent-platform-backend-data
docker run --rm \
  -v agent-platform_backend_data:/from \
  -v agent-platform-backend-data:/to \
  alpine sh -c 'cp -a /from/. /to/'
```

旧卷保留，确认新卷数据无误后再删除。

## 4. 注意事项

- `backend_data` 显式命名为 `agent-platform-backend-data`（OpenSandbox 的
  PVC 卷名必须符合 DNS-1123，不允许下划线）；其他卷仍带 Compose 项目前缀。
  **修改项目名会生成一个全新的空卷**，迁移时容易踩坑。
- 不要把 `/app/data` 打进镜像；当前实现没有这样做。
- 不要用多个后端副本共享同一个本地 workspaces 目录：AgentScope 的
  `LocalWorkspace` 是单机本地文件语义，没有跨节点锁。需要水平扩容时，
  应改为对象存储/共享文件系统并单独设计。
- Windows 盘符路径做高频小文件 bind mount 性能较差；生产环境优先 Linux。
