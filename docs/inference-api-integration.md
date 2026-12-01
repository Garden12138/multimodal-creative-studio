# Inference API 接入

图片和视频契约来自 multimodal-inference-api `v1.0.0`。音乐契约来自 `v1.1.0`。本仓库不修改那个仓库。完整音乐规则见 `spec/05-music3-integration.md`。

## 调用

Studio 后端使用 `Authorization: Bearer <INFERENCE_API_KEY>`。浏览器不持有这把密钥。

| Studio | Inference API 1.0.0 |
|---|---|
| `POST /api/generate/image` | `POST /v1/images/generations` |
| `GET /api/tasks/image/{task_id}` | `GET /v1/images/generations/{task_id}` |
| `POST /api/generate/video` | `POST /v2/video_generation` |
| `GET /api/tasks/video/{task_id}` | `GET /v2/query/video_generation/{task_id}` |
| `POST /api/generate/music` | `POST /v1/music/generations` |
| `GET /api/tasks/music/{task_id}` | `GET /v1/music/generations/{task_id}` |
| `GET /api/health` | `GET /v1/health` |
| `GET /api/tasks/image/{task_id}/file` | `GET /v1/files/{asset_id}` |
| `GET /api/tasks/video/{task_id}/file` | `GET /v2/files/{task_id}` |
| `GET /api/tasks/music/{task_id}/file` | `GET /v1/files/{asset_id}` |

图片创建体只有 `model=MiniMax-H3-Image`、`prompt`、`size`。`size` 为 `1024x1024` 或 `2048x2048`。成功创建时期望 HTTP 202。

视频创建体为 `model=MiniMax-H3`、一条文本、`resolution=768P`、`duration=5`。文生使用 `ratio=16:9`。图生和首末帧使用 `ratio=adaptive`，图片是 `data:image/...;base64`，角色为 `first_frame` 和 `last_frame`。成功创建时期望 HTTP 200 和 `task_id`。

音乐创建体为 `model=MiniMax-Music3`、`caption`、`lyrics`、`max_duration`，以及可选的 JSON 整数 `seed`。浏览器交给 Studio 的种子是十进制字符串，Studio 再转换成整数。成功创建时期望 HTTP 202。返回给浏览器的 `seed` 仍是字符串。`max_duration` 的允许范围是 0.04 到 360 秒；超过 60 秒只是参数边界，不是已实测时长。

查询结果里的签名 URL 不返回给浏览器。`file_ready` 只表示 Studio 当时认为可以代为下载，不保证文件此刻一定还在。

## 下载校验

允许的路径只有 `/v1/files/{32位十六进制}` 和 `/v2/files/{32位十六进制}`。查询参数只能是 `expires` 和 64 位十六进制 `signature`。视频绝对地址的端口必须等于 `INFERENCE_API_BASE_URL` 的端口。音乐只接受相对路径，绝对音乐地址直接拒绝。实际请求改写到该配置地址，查询字符串保持不变，并且 `allow_redirects=false`。文件请求不附带 API Key，因为签名本身可以下载。

音乐文件还要匹配 `audio/mpeg`、资产编号、SHA-256 和不超过 100 MiB 的大小。浏览器的单个 Range 由 Studio 在校验后的字节上切片。图片和视频不处理 Range。

## 历史

`localStorage` 键 `studio.v2.history` 保存任务索引和创作输入。图片和视频记录仍是 `task_id`、`media_type`、`mode`、`prompt`、`size`、`duration`、`created_at`。音乐记录另外保存 `lyrics`、`max_duration` 和字符串 `seed`。不保存状态、签名 URL 或 API Key。旧记录不迁移。重新打开页面后，逐条查询 8090。8090 没有任务列表接口，因此不做服务端历史，也不迁移旧 SQLite。

## 已删除

ComfyUI 图片和视频 Provider、旧 8089 Native Provider、Provider Registry、任务 Worker、SQLite 任务状态、workflow 解析，以及旧的 `/api/tasks` 和 `/api/v1/tasks`。
