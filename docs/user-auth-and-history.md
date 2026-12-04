# 用户认证与个人历史

Studio V3.1 在现有图片、视频、音乐页面上增加注册、登录和按账号隔离的历史。推理链路不变：浏览器只访问 Studio `:8088`，Studio 继续调用本机 Inference API `:8090`。

```text
Browser -> Studio :8088 -> Inference API :8090
```

Studio 的 SQLite 只保存用户、Session 和历史关联。它不保存媒体副本，也不是 Inference API 或 ComfyUI 的数据库。

## 本地运行

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

`requirements.txt` 新增 `argon2-cffi`。不要为了这个功能安装或升级 torch、CUDA 或其他推理依赖。

还没有 `.env` 时：

```bash
./scripts/start.sh --dry-run
./scripts/start.sh
```

`start.sh` 会从 `.env.example` 补上缺失的键，不会覆盖已经写好的 `INFERENCE_API_KEY`。和认证相关的键是：

| 变量 | 本地默认 | 作用 |
|---|---|---|
| `STUDIO_REGISTRATION_ENABLED` | `true` | 关闭后不能自助注册 |
| `STUDIO_USER_DB_PATH` | 空，表示 `data/studio-users.sqlite3` | Studio 用户库 |
| `STUDIO_SESSION_TTL_SECONDS` | `604800` | 登录保持 7 天 |
| `STUDIO_COOKIE_SECURE` | `false` | 当前 HTTP 必须为 false |

数据库文件、WAL 和 SHM 不要提交到 Git。第一次启动时目录不存在会自动创建。

浏览器打开 `http://127.0.0.1:8088`：

1. 注册一个用户。用户名 3–32 位，只能包含字母、数字、点、下划线和连字符。密码 12–128 位。注册成功会直接登录。
2. 刷新页面，应仍是登录状态。
3. 分别提交图片、视频或音乐。历史出现在对应工作区，刷新后还在。
4. 退出后再用另一个用户登录。看不到前一个用户的记录，也不能打开前一个用户的任务或文件地址。
5. 删除一条、清空当前工作区、清空全部历史后，列表里不再出现。推理服务里的任务和生成文件仍应保留。

旧浏览器记录不会自动归属。登录后如果本机还留着 `studio.v2.history` 或 `studio.v3.history.*`，页面会询问。只有点「导入到当前账号」才会写入当前用户。失败时这些键保持原样。成功后键仍保留，作为短期回退备份，正常列表只读服务端。每种模态旧版本最多 30 条，更早被挤掉的记录无法恢复。推理服务没有全量任务列表，不能从 8090 重建历史。

本地检查：

```bash
python -m unittest discover -s tests -t .
python -m compileall -q studio app.py tests scripts
node --check studio/history_store.js
bash -n scripts/start.sh
bash -n scripts/stop.sh
bash -n scripts/status.sh
bash -n scripts/lib.sh
```

这些测试使用假的推理响应，不占用 GPU。

## 104 部署

只更新 Studio。不要 SSH 进服务器后停止、重启或重新部署 8090、8189、8190。不要恢复已经下线的 8089。

当前版本对齐这个分支，不要检出旧的 `feature/inference-api-integration` 或 `feature/music3-integration`：

```bash
cd ~/ai-services/multimodal-creative-studio
git fetch origin
git switch feature/user-auth-history
git pull --ff-only origin feature/user-auth-history
git rev-parse HEAD
```

部署前在服务器上记录状态，并用 SQLite 在线备份复制用户库。不要把正在使用的数据库文件和 WAL 文件分别 `cp` 出来。Studio 可以继续运行，备份脚本会生成一个一致的快照。这个脚本只使用 Python 标准库，不导入 Argon2，所以可以在安装 `argon2-cffi` 之前执行。源库不存在时脚本跳过，首次部署不会因此失败。

```bash
BACKUP="$HOME/studio-backups/auth-history-$(date +%Y%m%d%H%M%S)"
mkdir -p "$BACKUP"
git rev-parse HEAD > "$BACKUP/commit.txt"
git status --short > "$BACKUP/status.txt"
git branch --show-current > "$BACKUP/branch.txt"
cp -p .env "$BACKUP/env"
chmod 600 "$BACKUP/env"
python3 scripts/backup_user_db.py \
  --source data/studio-users.sqlite3 \
  --dest "$BACKUP/studio-users.sqlite3"
chmod 600 "$BACKUP/studio-users.sqlite3" 2>/dev/null || true
```

`backup_state=skipped` 表示还没有用户库。`backup_state=ok` 表示快照已通过完整性检查，文件权限是 600。不要复制 Inference API 的数据库，也不要打包 ComfyUI 的输出目录。Studio 启动时会把用户库、WAL 和 SHM 收成 600；不要为了这个去改共享目录的权限。

拉代码后只在现有 Conda 环境 `h3-video-studio` 里安装 Argon2 绑定：

```bash
conda activate h3-video-studio
python -m pip install "argon2-cffi>=23.1.0,<26" -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip check
```

把下面四行补进现有 `.env`。如果键已经存在，只改值，不要整文件覆盖：

```dotenv
STUDIO_REGISTRATION_ENABLED=true
STUDIO_USER_DB_PATH=/home/bj-ai/ai-services/multimodal-creative-studio/data/studio-users.sqlite3
STUDIO_SESSION_TTL_SECONDS=604800
STUDIO_COOKIE_SECURE=false
```

`STUDIO_COOKIE_SECURE=false` 只为了当前内网 HTTP 能带上 Cookie。它不提供 TLS。Studio 不要暴露到公网。以后如果 8088 改成 HTTPS，再把这项改为 `true` 并重启 Studio。

启动前检查和启动：

```bash
cd ~/ai-services/multimodal-creative-studio
conda activate h3-video-studio
python -m pip check
python -m unittest discover -s tests -t .
python -m compileall -q studio app.py tests scripts
node --check studio/history_store.js
./scripts/start.sh --dry-run
./scripts/stop.sh
./scripts/start.sh
curl -fsS --noproxy '*' http://127.0.0.1:8088/api/health
```

`start.sh` 仍然是单 worker，并且只管理 8088。健康检查可以匿名访问，响应里不应出现密钥、用户库绝对路径或签名地址。

浏览器验收：

1. 打开 `http://192.168.10.104:8088`，未登录时只能看到注册和登录。
2. 注册用户 A，生成一张图片或一段音乐，刷新后记录还在。
3. 退出，注册用户 B。B 看不到 A 的记录。把 A 的任务地址直接粘到地址栏，应是 404。
4. A 重新登录，删除一条记录，再清空一个工作区。列表不再显示。到 8090 查询同一个任务编号，任务和文件仍在。
5. 如果这台浏览器还有旧历史，先点「暂不导入」确认列表不变；再点「导入到当前账号」。导入后不要手动清空 `localStorage`。

## 回滚

回滚只回到部署前的 Studio 代码，并只重启 8088。

```bash
cd ~/ai-services/multimodal-creative-studio
./scripts/stop.sh
git checkout --detach "$(cat "$BACKUP/commit.txt")"
# 如部署时改过 .env，从备份恢复并保持 600
cp -p "$BACKUP/env" .env
chmod 600 .env
if [[ -f "$BACKUP/studio-users.sqlite3" ]]; then
  cp -p "$BACKUP/studio-users.sqlite3" data/studio-users.sqlite3
  chmod 600 data/studio-users.sqlite3
  rm -f data/studio-users.sqlite3-wal data/studio-users.sqlite3-shm
fi
./scripts/start.sh
curl -fsS --noproxy '*' http://127.0.0.1:8088/api/health
```

恢复用户库时只替换这一份已经通过完整性检查的快照，并删掉它旁边可能残留的 WAL/SHM，避免旧日志重放到新快照上。不要删除 Inference API 或 ComfyUI 的文件。

回滚时不要做这些事：

- 不要删除 `data/studio-users.sqlite3`。先把现库另存一份，确认旧页面可用后再决定是否保留。
- 不要删除 `data/`、`outputs/`、Inference API 的库或 ComfyUI 的生成文件。
- 不要停止或重启 8090、8189、8190。
- 不要恢复 8089。
- 不要清空浏览器里的 `studio.v2.history` 和 `studio.v3.history.*`。旧页面会重新读取它们。

回滚后的旧页面没有登录。它只能看到当前浏览器还留着的本地历史，看不到已经只写进新库的账号历史。所以回滚前要保留 SQLite 备份。新版本再次部署后，这份库可以继续用，不需要从推理服务重建。

## 行为说明

- 密码使用 Argon2id。数据库不保存明文密码，也不保存原始 Session token，只保存 Session token 的哈希。
- 同一个 Session 的 CSRF token 在登录期间保持不变，服务端保存这一枚 token，多个标签页调用 `/api/auth/me` 会拿到同一个值。它不能代替 HttpOnly Session Cookie。无效 token 仍然拒绝。退出登录会撤销整个 Session。
- Cookie 名是 `studio_session`，HttpOnly、SameSite=Lax、Path=/。前端不把 Session 或 CSRF 写入 localStorage。
- 退出登录只有在服务端返回 204 时才显示成功。Session 已经失效时回到登录页。403、500 或网络失败会留在工作台并提示错误，不会清掉当前页面上的历史。
- 登录失败不区分用户名不存在和密码错误。注册和登录有基本失败次数限制，限制只在单个 Studio 进程的内存里，和单 worker 启动方式一致。
- 生成请求成功后才写历史。如果推理任务已经创建但 Studio 写库失败，接口返回「任务可能已提交，但历史保存失败」，不会删除上游任务，也不会自动再提交一次。
- 查询和下载会先确认这条 `task_id` 属于当前用户。不属于本人、或已经从历史里删除的，统一返回 404。底层推理记录不受影响。
