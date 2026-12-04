# 104 部署说明

主机 `192.168.10.104`。Studio 只做页面层。不要改 ComfyUI workflow、模型或 GPU。不要停止 8090、8189、8190。

| 服务 | 地址 | Studio |
|---|---|---|
| Studio | `0.0.0.0:8088` | 浏览器入口 |
| Inference API | `127.0.0.1:8090` | 唯一的上游 |
| 视频 ComfyUI | `127.0.0.1:8189` | 不直接调用 |
| 图片 ComfyUI | `127.0.0.1:8190` | 不直接调用 |
| 旧 Native API | `127.0.0.1:8089` | 不再调用 |

Inference API 的 `INFERENCE_PUBLIC_BASE_URL` 可以仍是 `http://192.168.10.104:8090`。Studio 的 `INFERENCE_API_BASE_URL` 使用 `http://127.0.0.1:8090`。视频签名 URL 上的局域网地址会被改写到本机 8090，签名查询保持不变。

## 当前部署入口（V3.1）

现在要部署的是用户认证与个人历史。只执行下面这一组检出命令，然后再按 `docs/user-auth-and-history.md` 备份、补 `.env`、安装依赖并只重启 8088。

```bash
cd ~/ai-services/multimodal-creative-studio
git fetch origin
git switch feature/user-auth-history
git pull --ff-only origin feature/user-auth-history
git rev-parse HEAD
```

不要停止或重启 8090、8189、8190，不要恢复 8089。后文出现的 `feature/inference-api-integration` 和 `feature/music3-integration` 都是历史部署记录，不是当前版本的检出目标。

## 历史记录：Inference API 集成部署

以下步骤是接入 Inference API 时的记录，不是 V3.1 当前部署步骤。

## 部署 Studio

这次只替换 8088 上的 Studio。下面每一步都在 `~/ai-services/multimodal-creative-studio` 执行。不要使用 Miniconda base 的 `python3`，也不要使用仓库里的旧 `.venv`。Studio 用原来的 Conda 环境 `h3-video-studio`。

不要停止 8090、8189、8190。不要把密钥打印到终端，也不要执行 `cat .env`。8089 已由操作人员在页面验收后下线，Studio 不依赖它。

### 1. 对齐代码

```bash
cd ~/ai-services/multimodal-creative-studio
git fetch origin
git checkout feature/inference-api-integration
git pull --ff-only origin feature/inference-api-integration
git rev-parse --short HEAD
```

当前说明对应的提交从 `cec1367` 开始。更早的提交里，`start.sh` 仍可能优先选中 `.venv`。

### 2. 固定 Conda 解释器

```bash
unset STUDIO_PYTHON
export STUDIO_PYTHON="$HOME/miniconda3/envs/h3-video-studio/bin/python"
test -x "$STUDIO_PYTHON"
"$STUDIO_PYTHON" -c 'import fastapi,uvicorn,requests,multipart,PIL,httpx; print("python-ok")'
```

这里必须打印 `python-ok`。如果失败，停下来，不要改用 `.venv` 或 base `python3`。

可选的本地 mock 测试：

```bash
"$STUDIO_PYTHON" -m unittest discover -s tests -t .
```

这 28 项通过只说明代码和依赖可用，不是 104 真生成。

### 3. 把 8090 的密钥写入 Studio `.env`

机器上已经有旧 `.env`。不要执行 `cp .env.example .env` 或 `cp -n .env.example .env`，否则会留下一份没有密钥的旧文件。

Studio 需要这两个值：

```dotenv
INFERENCE_API_BASE_URL=http://127.0.0.1:8090
INFERENCE_API_KEY=<与正在运行的 8090 相同>
```

密钥来自 8090 进程工作目录里的 `.env`。Inference API 优先读 `INFERENCE_API_KEY`；这个值为空时才使用 `H3_MINIMAX_API_KEY`。下面的脚本只复制实际生效的那一个，并写回 Studio 的 `.env`。它打印长度，不打印密钥。

```bash
pid=$(ss -ltnp | sed -n 's/.*:8090 .*pid=\([0-9][0-9]*\).*/\1/p' | head -n 1)
test -n "$pid"
API_DIR=$(readlink -f "/proc/${pid}/cwd")
echo "8090 目录：$API_DIR"
test -f "$API_DIR/.env"

"$STUDIO_PYTHON" - "$API_DIR" <<'PY'
import sys
from pathlib import Path

api_dir = Path(sys.argv[1])
studio = Path(".env")

def parse(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values

source = parse(api_dir / ".env")
key = source.get("INFERENCE_API_KEY") or source.get("H3_MINIMAX_API_KEY") or ""
if len(key) < 24:
    raise SystemExit("8090 的 .env 里没有可用密钥")

lines = studio.read_text(encoding="utf-8").splitlines() if studio.is_file() else []

def upsert(items: list[str], name: str, value: str) -> list[str]:
    output: list[str] = []
    found = False
    for item in items:
        if item.startswith(name + "="):
            output.append(f"{name}={value}")
            found = True
        else:
            output.append(item)
    if not found:
        if output and output[-1] != "":
            output.append("")
        output.append(f"{name}={value}")
    return output

lines = upsert(lines, "INFERENCE_API_BASE_URL", "http://127.0.0.1:8090")
lines = upsert(lines, "INFERENCE_API_KEY", key)
studio.write_text("\n".join(lines) + "\n", encoding="utf-8")
studio.chmod(0o600)
print("base_url http://127.0.0.1:8090")
print("api_key present")
print("api_key_length", len(key))
PY
```

然后用这把密钥访问 8090，确认它确实被接受。输出里只有状态码，没有密钥：

```bash
"$STUDIO_PYTHON" - <<'PY'
from pathlib import Path
import requests

values = {}
for raw in Path(".env").read_text(encoding="utf-8").splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in raw:
        continue
    key, value = raw.split("=", 1)
    values[key.strip()] = value.strip().strip("\"'")
base = values["INFERENCE_API_BASE_URL"].rstrip("/")
session = requests.Session()
session.trust_env = False
response = session.get(
    base + "/v1/health",
    headers={"Authorization": "Bearer " + values["INFERENCE_API_KEY"]},
    timeout=10,
)
print("v1_health", response.status_code)
if response.status_code == 200:
    print("inference", response.json().get("status"))
PY
```

`v1_health` 必须是 `200`。如果是 `401`，说明写入的密钥和正在运行的 8090 不一致，不要启动 Studio。

### 4. 启动

```bash
STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh --dry-run
STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh
curl -fsS --noproxy '*' http://127.0.0.1:8088/api/health
echo
```

`--dry-run` 只检查，不停止进程，也不改 `.env`。正式的 `start.sh` 只替换 8088 上的 `uvicorn app:app`。健康检查应显示 `"web":"ok"`，并且 `inference` 不是 `misconfigured`。

然后打开 `http://192.168.10.104:8088`，按 `docs/studio-v2-acceptance.md` 的页面清单操作。每次提交只应在 8090 产生一个任务。

停止页面：

```bash
./scripts/stop.sh
```

这只停止 Studio。

## 旧 8089 下线

操作人员确认：104 页面验收通过后，8089 上的旧 Native API 已下线。本次文档收尾没有再次执行 `ss` 或请求 8089，因此没有独立的端口记录。不要删除 `~/ai-services/h3-minimax-native-v2`。不要对 8090、8189、8190 发信号。

当时使用的核对和停止方式如下，供回退时对照：

```bash
ss -ltnp | awk '/:8088|:8089|:8090|:8189|:8190/'
```

确认 8089 的命令行属于 `~/ai-services/h3-minimax-native-v2`，并且不是 `inference.runtime` 或 Studio。然后只停止那个进程：

```bash
cd ~/ai-services/h3-minimax-native-v2
if [[ -x ./scripts/stop.sh ]]; then
  ./scripts/stop.sh
else
  # 把 PID 换成上一则 ss 里已经核对过的 8089 进程。
  kill -TERM <已核对的 8089 PID>
fi
ss -ltnp | awk '/:8089|:8090|:8189|:8190/'
```

下线后 8090、8189、8190 仍应保持监听。再打开 Studio 做一次图片和一次视频，确认页面没有回到 8089。

回退时不要恢复 Studio 的旧代码，除非页面本身也要退回。只把旧 API 按它原来的方式重新启动：

```bash
cd ~/ai-services/h3-minimax-native-v2
if [[ -x ./scripts/start.sh ]]; then
  ./scripts/start.sh
else
  # 使用该目录原来的启动命令，而不是 Studio 的 start.sh。
  true
fi
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8089/v2/health
```

如果 Studio 页面也要退回旧实现，在 Studio 目录切回部署前的提交再执行 `./scripts/start.sh`。不要删除 `h3-minimax-native-v2` 目录。

## 历史记录：Music3 升级

下面两节，以及其中的 `feature/music3-integration` 命令，是 Music3 上线时的记录，不是 V3.1 当前部署步骤。

这一节是操作手册。2026-12-01 的 104 页面验收已经完成，证据在 `docs/reports/studio-v3-final-acceptance-2026-12-01.md`。升级时先核对实际 SHA，再执行下面的命令。不要在未核对 SHA 时猜测提交。

Studio 仍用 Conda 环境 `h3-video-studio`，不要改用 Inference API 的环境或仓库旧 `.venv`。不新增音乐密钥、端口或 GPU 参数。只重启 8088。8090、8189、8190 保持运行，8089 不要恢复。

升级前先记录并备份，备份放在仓库外，权限保持 600。不要打印密钥，也不要清空浏览器 `localStorage`：

```bash
conda activate h3-video-studio
cd ~/ai-services/multimodal-creative-studio
export STUDIO_PYTHON="$CONDA_PREFIX/bin/python"
test -x "$STUDIO_PYTHON"
git status --short --branch
git log -1 --oneline
ss -lntp | grep -E ':(8088|8089|8090|8189|8190)\b'
./scripts/status.sh
curl --noproxy '*' -fsS http://127.0.0.1:8088/api/health
umask 077
BACKUP="$HOME/ai-services/backups/studio-before-music3-$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP"
git rev-parse HEAD > "$BACKUP/commit.txt"
git branch --show-current > "$BACKUP/branch.txt"
cp -a .env "$BACKUP/.env"
chmod 600 "$BACKUP/.env"
```

如果 104 的 origin 只跟踪一个分支，先补上目标分支的 refspec，再 fetch。不要 `reset --hard` 或 `clean`：

```bash
BRANCH=feature/music3-integration
REFSPEC="+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"
if ! git config --get-all remote.origin.fetch | grep -Fxq "$REFSPEC"; then
    git config --add remote.origin.fetch "$REFSPEC"
fi
git fetch origin
git rev-parse "origin/$BRANCH"
./scripts/stop.sh
ss -lntp | grep -E ':(8088|8090|8189|8190)\b'
if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
    git switch "$BRANCH" && git merge --ff-only "origin/$BRANCH"
else
    git switch --track -c "$BRANCH" "origin/$BRANCH"
fi
git rev-parse HEAD
"$STUDIO_PYTHON" -m pip check
"$STUDIO_PYTHON" -m unittest discover -s tests -t . -v
"$STUDIO_PYTHON" -m compileall -q studio app.py
STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh --dry-run
STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh
./scripts/status.sh
curl --noproxy '*' -fsS http://127.0.0.1:8088/api/health
```

健康结果里的 `providers.image`、`providers.video`、`providers.music` 要分别查看。顶层 `inference` 为 ok 不能单独代表音乐可用。8089 不应重新监听。

页面打开 `http://192.168.10.104:8088`。音乐验收输入、刷新和下载步骤见 `spec/05-music3-integration.md` 与 `docs/studio-music3-implementation.md`。需要检查 Range 时，只用刚刚生成的 Studio 任务编号：

```bash
TASK_ID='<实际32位任务ID>'
curl --noproxy '*' -sS -D - -o /tmp/studio-music-range.bin \
  -H 'Range: bytes=0-1' \
  "http://127.0.0.1:8088/api/tasks/music/$TASK_ID/file"
```

预期是 206、`audio/mpeg`、`Content-Range` 和 2 字节。不要把上游签名地址贴进命令。

回退只动 Studio。先 `./scripts/stop.sh`，确认工作区没有新的本地修改，再按 `$BACKUP/commit.txt` 里的旧 SHA 检出。分支已经移动时用该 SHA 做 detached checkout，不要覆盖分支。必要时从同一次备份恢复 `.env` 并 `chmod 600`。然后用原来的 Conda 和 `./scripts/start.sh` 启动。保留浏览器历史。旧页面可能暂时不认识音乐记录，回退后不要提交新任务把历史覆盖掉。不要恢复 8089，也不要停止 8090、8189、8190。

## 播放和历史修复后的更新

`cfc2a50` 之后的页面修复仍只替换 8088 上的 Studio。不要清空浏览器 `localStorage`，否则旧的 `studio.v2.history` 无法拆进三个新键。已经不在这个键里的记录，页面无法恢复。

```bash
cd ~/ai-services/multimodal-creative-studio
git fetch origin
git switch feature/music3-integration
git merge --ff-only origin/feature/music3-integration
git rev-parse HEAD
"$STUDIO_PYTHON" -m unittest discover -s tests -t . -v
./scripts/stop.sh
STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh
curl --noproxy '*' -fsS http://127.0.0.1:8088/api/health
```

浏览器强制刷新 `http://192.168.10.104:8088`。分别打开图片、视频、音乐，确认只看到对应历史。音乐结果卡应能直接播放和下载，页面左侧不再有试听栏。

## 页面操作

1. 打开 `http://192.168.10.104:8088`。页头应分别显示图片、视频和音乐状态。音乐不可用时，图片和视频仍可提交。
2. 切到图片，分别用 1024×1024 和 2048×2048 各生成一张，确认预览和下载。
3. 切到视频。文生视频直接提交。图生视频上传一张参考图。首末帧上传两张图。三种都要能播放和下载。
4. 刷新页面。刚才的任务还在，并且状态来自 8090，而不是本地缓存的“已完成”。
5. 查看页面源代码和网络请求，确认没有 `INFERENCE_API_KEY`，也没有发往 8189、8190、8089 的请求。
6. 同一次点击只产生一个 8090 任务。失败或“提交状态不确定”时不要再点一次，除非确实要新建另一个任务。
7. 音乐模式使用曲风描述，歌词可选。先用 15 秒做页面验收。超过 60 秒的最大时长尚未作为 Studio 真机能力验收，不要把它当成已测时长。
8. 音乐任务生成中刷新页面，应恢复同一个任务编号，不应自动再创建。完成后用页面播放、暂停、拖动和下载。下载响应应为 `audio/mpeg`。

## 用户认证与个人历史

这一步仍然只替换 8088 上的 Studio。不要停止或重启 8090、8189、8190，不要恢复 8089，也不要删除推理任务或生成文件。上面的 Inference API 和 Music3 步骤是当时的部署记录，不要拿来覆盖这次分支。

当前 V3.1 先把代码对齐到 `feature/user-auth-history`：

```bash
cd ~/ai-services/multimodal-creative-studio
git fetch origin
git switch feature/user-auth-history
git pull --ff-only origin feature/user-auth-history
git rev-parse HEAD
```

然后按 `docs/user-auth-and-history.md` 做在线备份、补 `.env`、安装 `argon2-cffi`、跑测试并只重启 8088。部署时只给现有 `.env` 补上下面这些键，不要覆盖 `INFERENCE_API_KEY`：

```dotenv
STUDIO_REGISTRATION_ENABLED=true
STUDIO_USER_DB_PATH=/home/bj-ai/ai-services/multimodal-creative-studio/data/studio-users.sqlite3
STUDIO_SESSION_TTL_SECONDS=604800
STUDIO_COOKIE_SECURE=false
```

当前是内网 HTTP，`STUDIO_COOKIE_SECURE` 必须保持 `false`。改成 HTTPS 之后再设为 `true`。

员工浏览器里的旧历史不会自动绑到第一个登录的人。登录后页面会询问是否导入。确认之前不要清空 `localStorage`。删除 Studio 历史不会删除 8090 里的任务。
