# Multimodal Creative Studio

本地图片、视频和音乐创作页面。浏览器只访问 Studio；Studio 再调用 multimodal-inference-api。图片和视频走已经接入的 1.0.0 路由，音乐走 1.1.0 的文生音乐路由。Studio 不加载模型，不管理 GPU，也不直接请求 ComfyUI。

```text
Browser -> Studio :8088 -> Inference API :8090 -> 图片 / 视频 / 音乐推理
```

旧的 Native API `:8089` 不再被 Studio 调用。操作人员确认它已在 104 验收后下线。Music3 的当前规格见 `spec/05-music3-integration.md`。

## 本地检查

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -t .
```

2026-11-16 的图片和视频验收见 `docs/studio-v2-acceptance.md`，当时是 29 项 mock 测试。Music3 的本地 mock 结果见 `docs/studio-music3-implementation.md`。这些都不是 104 真生成，也不是人工试听结论。

## 配置

还没有 `.env` 时，复制 `.env.example`。104 上如果已经有旧 `.env`，不要用 `cp -n` 覆盖；把 `INFERENCE_API_BASE_URL` 和 `INFERENCE_API_KEY` 补进去。`./scripts/start.sh` 会在没有 `.env` 时从示例生成，并给旧文件补上缺失的键，但不会从 8089 复制密钥，也不会打印密钥。

`INFERENCE_API_BASE_URL` 默认是 `http://127.0.0.1:8090`。密钥只留在 Studio 后端。

## 启动

```bash
./scripts/start.sh --dry-run
./scripts/start.sh
```

脚本只管理 Studio。它会探测 8090、8089、8189、8190，但不启动、不停止、不重启这些进程。104 上的现有 Python 可以用 `STUDIO_PYTHON` 指定，避免为了页面再装一套模型环境。

```bash
./scripts/status.sh
./scripts/stop.sh
```

浏览器打开 `http://127.0.0.1:8088`。104 上是 `http://192.168.10.104:8088`。

图片、视频、音乐各自保存浏览器历史，键名分别是 `studio.v3.history.image`、`studio.v3.history.video`、`studio.v3.history.music`。旧的 `studio.v2.history` 会在打开页面时拆开，原键保留。刷新后用任务编号向 8090 查询真实状态。旧的 Studio SQLite 不迁移。

接入细节见 `docs/inference-api-integration.md`，音乐契约见 `spec/05-music3-integration.md`，104 操作见 `docs/deployment-104.md`。
