# Music3 集成规格

状态：当前实现规格。本文描述 Studio 仓库里已经落地的音乐能力。它不是 104 真机验收结论，也没有把 360 秒生成写成已实测能力。

历史规格 `spec/00` 至 `spec/04` 仍保留作对照。那些文档里的 `:8089`、直连 ComfyUI 和 SQLite 不是当前架构。

## 基线

- Studio 功能分支：`feature/music3-integration`，从 `main` `1fc5083441c636508b4244cf1415f70230b7acfe` 拉出。
- 上游契约：multimodal-inference-api `v1.1.0`（`6beb816d20260e6892d19983b2401b2f7598bf71`）。104 已验收运行的 `14f8637` 与该音乐接口一致；Studio 不因为版本文档差异去改推理服务。
- 浏览器只访问 Studio `:8088`。Studio 只访问配置的 `INFERENCE_API_BASE_URL`（104 上是 `http://127.0.0.1:8090`）。不新增端口，不读取推理数据库，不调用音乐 ComfyUI。

## 产品行为

音乐是同一个页面上的第三种模态，模式固定为文生音乐 `t2m`。默认仍进入视频。图片分辨率、视频文生 / 图生 / 首末帧、5 秒视频和上传校验保持原样。

音乐模式使用主输入框作为曲风描述，另有可折叠歌词。歌词可以为空，保留换行和 `[Verse]`、`[Chorus]` 这类标签。空歌词不保证成片绝对无人声。时长快捷项是 15、30、60 秒，默认 15。自定义值是 0.04 到 360 的有限数字，不要求是 0.04 的倍数。页面把该值标成请求的最大时长，而不是成片长度承诺。超过 60 秒会提示尚未真实验证，且长任务可能超过 90 分钟上游超时；取消确认不会发请求，确认后一次点击只发一次创建请求。

种子是可选文本框，`type=text`、`inputmode=numeric`。留空则不上传 `seed`，由上游随机。页面不用 JavaScript `Number` 解析种子。

曲风描述的 Studio 输入上限是 4000 个字符，歌词是 20000 个字符。这是页面和 Studio 校验限制，不是模型契约。图片和视频原来的长度限制不变。

三种模态各自保留草稿。提交成功后只清空本次提交所属模态的输入；失败保留输入。切换模态不会把歌词或参考图写进另一种请求。历史在拿到有效 `task_id` 之后才写入。网络中断或响应无法解析时提示可能已经提交，不自动再 POST。

图片、视频、音乐都使用纵向工作台：顶部是品牌和健康状态，中间只显示当前模态的对话，底部是输入框。音乐结果卡内嵌原生 `<audio controls preload="metadata">`，不再有左侧试听栏或单独的试听按钮。页面不自动播放，不画波形，也不显示伪造的百分比或剩余时间。开始播放一条音乐时，其他正在播放的音频会暂停。播放结束后可以再次从头播放。轮询不重建未变化的播放器。生成成功和文件可下载是两件事：任务可以已经成功，而 `file_ready` 仍为 false。此时只能手动重新获取任务和文件，不能因此再生成一次。

## 浏览器接口

| 浏览器 → Studio | Studio → Inference API | 成功状态 |
|---|---|---|
| `POST /api/generate/music` | `POST /v1/music/generations` | 202 |
| `GET /api/tasks/music/{task_id}` | `GET /v1/music/generations/{task_id}` | 200 |
| `GET /api/tasks/music/{task_id}/file` | 先查任务，再 GET 校验后的 `/v1/files/{asset_id}` | 200 / 206 |
| `GET /api/health` | `GET /v1/health` | 200 |

图片和视频的路径、状态码和字段不变。不恢复 `/api/v1/tasks` 或旧的 `/api/tasks`。

创建请求只接受 `caption`、`lyrics`、`max_duration`、`seed`。`caption` 去掉首尾空白后不能为空。`lyrics` 缺省为空字符串，提供时必须是字符串。`max_duration` 必须是有限数字且在 0.04 到 360 之间，布尔值、字符串、NaN、Infinity 和溢出都拒绝。当前 JSON 解析器接受 `NaN` / `Infinity` 时，Studio 返回 422，不会把它们交给上游。非法 JSON 或非对象返回 400，非 JSON 媒体类型返回 415。

`seed` 只能是十进制数字字符串，允许去掉前导零，范围是 0 到 18446744073709551615。拒绝符号、小数、指数、空串、Unicode 数字和 JSON 数字。Studio 用 Python `int()` 转成上游 JSON 整数；响应再转回十进制字符串。浏览器响应里的 `seed` 不会是 JSON number，因此不会经过 JavaScript 安全整数。

上游模型名由 Studio 固定写成 `MiniMax-Music3`。创建响应必须带 32 位小写十六进制 `task_id`、正确的模型和可接受的时长、种子。无效响应是 502，不会当成成功。`submitting` 仍显示为 `running`。未知状态是 `needs_review`，不是成功。

查询的公开结果沿用 `TaskSnapshot.public()`，音乐只额外给出 `max_duration` 和字符串 `seed`。不返回上游 `assets`、签名 URL 或密钥。没有单独的成片时长字段；播放器能读到 metadata 时才显示浏览器时长。

## 文件代理

音乐文件只接受相对路径 `/v1/files/{32位十六进制}`，查询参数恰好是一个 `expires` 和一个 64 位十六进制 `signature`。拒绝绝对地址、协议相对地址、凭据、反斜杠、fragment、重复或额外参数、路径穿越。实际请求固定发到 `INFERENCE_API_BASE_URL`，不跟随重定向，不使用环境代理，文件 GET 不带 Bearer。视频绝对 URL 仍按原规则改写到配置的上游主机，这项没有改成音乐的“只接受相对路径”。

可用资产必须是 `audio/mpeg`，`asset_id` 与 URL 路径一致，且不能等于任务编号。`sha256` 为 64 位小写十六进制，`size_bytes` 为正整数且不超过 100 MiB。多个资产时使用第一项合法音乐资产。没有合法项时任务仍可成功，但 `file_ready` 为 false。

下载后再核对 MIME、非空内容、字节数和 SHA-256。不一致返回 502，不把 HTML 或错误页当作音频。签名每次读取前都重新查询任务。

无 Range 时返回 200 和完整内容。单个 `bytes=start-end`、`bytes=start-`、`bytes=-suffix` 在已校验的字节上切片，返回 206 和 `Content-Range`。超出结尾的 end 会夹到最后一个字节；suffix 大于总长度时返回覆盖全文件的 206。非法、多段或无法满足的 Range 返回 416 和 `Content-Range: bytes */total`。响应带 `Accept-Ranges: bytes`、`Cache-Control: private, no-store`、`X-Content-Type-Options: nosniff`。默认 inline；`download=1` 为 attachment，文件名是 `studio_` 加任务编号前 8 位和 `.mp3`。

这个切片不会把 Range 转给上游。每次 Range 都可能重新下载并校验整段 MP3。个人使用和短音频可以接受，它不是流式生成，也没有为高并发做缓存。图片和视频代理不解释 Range。

## 健康与历史

`/api/health` 增加 `providers.music.status`。上游没有音乐项时，音乐为 `unreachable`，图片和视频仍使用各自状态。缺少密钥时三项都是 `misconfigured`。顶层 `inference` 继续使用上游原来的汇总值，不因为音乐单项失败而改写。页面同时显示三项，不用一个总状态代表音乐可用。

历史按模态分开，每种最多 30 条：`studio.v3.history.image`、`studio.v3.history.video`、`studio.v3.history.music`。记录保存 `task_id`、`media_type`、`mode`、`prompt`、`created_at`，图片另有 `size`，视频另有 `duration`，音乐另有 `lyrics`、`max_duration` 和字符串 `seed`。不保存状态、签名、上游 URL、密钥或音频字节。

打开页面时，如果还存在 `studio.v2.history`，就按 `media_type` 拆进三个新键。同 `task_id` 的已有新记录不会被旧记录覆盖。旧键保留，不删除、不覆盖。迁移可以重复执行；三个新键和迁移标记都写入成功后，才记住这次旧数据的指纹。单条损坏记录会被跳过。已经被旧的合计 30 条上限挤出浏览器的记录，前端无法恢复。推理服务没有任务列表接口，页面不会虚构历史。刷新后的种子以查询结果里的字符串为准。

## 部署边界

104 继续使用 Conda 环境 `h3-video-studio`，用 `STUDIO_PYTHON` 指向该环境的 Python。不改用推理服务的环境，也不启用仓库里的旧 `.venv`。升级只停止并启动 8088；8090、8189、8190 和音乐推理进程保持运行。不需要新的音乐密钥或端口。操作步骤和回退命令见 `docs/deployment-104.md`。本规格不表示这些步骤已经在 104 执行。
