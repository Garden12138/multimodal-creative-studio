# Studio Music3 实现记录

后续结论以 `docs/reports/studio-v3-final-acceptance-2026-12-01.md` 为准。本文保留实现当时的记录和当时的测试数字。

结论：`READY_FOR_104_ACCEPTANCE`（实现当时）

这是本地实现和 mock 验收记录。下文里「104 页面验收、真实 GPU 生成和人工试听都还没有做」描述的是写这份实现记录时的状态，不代表最终验收结论。

## 使用反馈修复

104 已部署 `cfc2a50` 并完成真实音乐生成。使用中有四个问题：试听按钮没有播放、音乐左侧试听栏不需要、图片和视频旧历史在各自工作台里看不到，而且三种模态不应共用对话。

根因：

- `chooseMusic()` 只记录选中任务并移动唯一播放器，没有开始播放。宽屏时播放器还在左侧栏，结果卡上的按钮因此没有可见反应。
- 音乐模式使用了独立双栏，和已经验收的图片、视频纵向工作台不一致。
- `studio.v2.history` 把图片、视频、音乐放在同一列表，并且合计只留 30 条。切换模态不会更换当前对话，所以图片或视频工作台里会看到别的模态，较早的记录也可能被新音乐挤出列表。

修复后，成功的音乐结果卡内嵌原生音频控件，播放一条时暂停其他音频，轮询不重建正在使用的播放器。三种模态都是纵向对话。历史改为 `studio.v3.history.image`、`studio.v3.history.video`、`studio.v3.history.music`，每种 30 条。打开页面时把 `studio.v2.history` 按 `media_type` 拆入新键，旧键保留。仓库里实际用过的浏览器历史键只有 `studio.v2.history`；更早的 V1 页面不使用 `localStorage`。已经被合计 30 条上限挤掉、因而不在旧键里的记录，前端无法恢复。推理服务没有任务列表，这次没有从数据库导入任务。

2026-12-01 的本地 mock 浏览器检查：旧混合记录拆成三条独立历史，刷新不重复；图片工作台只显示图片，视频和音乐同样隔离；查询未完成时切到图片，不会把音乐对话画进来，回到音乐仍是同一个任务。两条成功音乐各有一个暂停的播放器，`play()` 后开始播放，播放第二条时第一条暂停，结束位置会回到开头。轮询 7 秒后播放进度仍是 0.42 秒。重新加载文件没有新增生成请求。`Range: bytes=0-1` 仍是 206、`audio/mpeg`、2 字节。390px 下没有横向溢出，也没有左侧试听栏。这些仍是本地 mock，不是 104 复验。

## 基线

| 项 | 值 |
|---|---|
| 起始提交 | `1fc5083441c636508b4244cf1415f70230b7acfe`（`main`，与 `origin/main` 一致） |
| 起始测试 | `.venv/bin/python -m unittest discover -s tests -t .`：`Ran 29 tests`，`OK`，exit 0 |
| 当前分支 | `feature/music3-integration` |
| 当前 HEAD | 仍是上面的起始提交。改动还在工作区，未提交、未推送、未合并、未打标签 |
| 上游契约 | Inference API `v1.1.0` `6beb816d20260e6892d19983b2401b2f7598bf71`。104 已运行的 `14f8637` 与该音乐接口一致 |
| 未纳入提交的用户目录 | `multimodal-creative-studio-spec-v1/` 保持原样，没有修改 |

开发包只在临时目录阅读，没有放进仓库。

## 改动

修改：

- `studio/validation.py`：音乐请求白名单、时长和十进制 seed。
- `studio/inference_client.py`：音乐创建、查询、资产选择、哈希校验、健康里的独立 `providers.music`。
- `studio/api/routes.py`：`POST /api/generate/music`，以及音乐文件的单个 Range。
- `index.html`：音乐模式、试听区和历史兼容。图片和视频的原控件还在。
- `tests/test_api.py`：健康断言补上音乐为 `unreachable` 的旧上游样例，原有图片和视频断言保留。
- `tests/test_frontend.py`：音乐改为正向契约，仍然禁止浏览器出现 8089、8090、8189、8190、8191、ComfyUI 和密钥。
- `README.md`、`docs/architecture.md`、`docs/inference-api-integration.md`、`docs/deployment-104.md`、`docs/provider-integration.md`、`docs/studio-v2-acceptance.md`、`docs/104-integration-and-acceptance.md`、`spec/00-constitution.md`。

新增：

- `spec/05-music3-integration.md`
- `docs/studio-music3-implementation.md`
- `tests/test_music.py`
- `tests/fixtures/music_contract.json`（合成样例，不是真实任务、密钥或可播放音频声明）

没有修改 `multimodal-inference-api`、脚本依赖、`studio/config.py` 或 `studio/http_client.py`。没有新增数据库、前端框架或音乐专用密钥。

## 页面和接口

浏览器只调用 Studio。音乐创建为 `POST /api/generate/music`，Studio 转发到 `POST /v1/music/generations`，模型固定为 `MiniMax-Music3`。种子在浏览器侧是十进制字符串，后端用 Python `int()` 转成 JSON 整数，再把上游整数转回字符串。`9007199254740993` 和 `18446744073709551615` 都按原值往返。

`cfc2a50` 曾使用左侧试听栏和共用的 `studio.v2.history`。该布局和共用历史已由上面的使用反馈修复取代。

音乐文件支持单个 Range。每次 Range 都可能重新下载整段 MP3，这是当前实现的代价，不是流式服务。超过 60 秒只提示风险，不表示 360 秒已经实测。

## 本地自动化

2026-12-01 在本仓库 `.venv` 执行。0 失败，0 跳过。有一条既有的 Starlette `httpx` / `httpx2` 弃用警告，测试结果仍是 `OK`。

| 命令 | 结果 | exit |
|---|---|---|
| `.venv/bin/python -m pip check` | `No broken requirements found.` | 0 |
| `.venv/bin/python -m unittest discover -s tests -t .` | `Ran 47 tests in 0.811s`，`OK` | 0 |
| `.venv/bin/python -m compileall -q studio app.py tests scripts/prepare_env.py` | 无输出 | 0 |
| `bash -n scripts/start.sh` | 通过 | 0 |
| `bash -n scripts/stop.sh` | 通过 | 0 |
| `bash -n scripts/status.sh` | 通过 | 0 |
| `bash -n scripts/lib.sh` | 通过 | 0 |
| 从 `index.html` 抽出脚本后 `node --check` | 846 行通过，临时文件已删除 | 0 |
| `git diff --check` | 无输出 | 0 |
| 仓库内 Markdown 相对链接 | 0 个缺失 | 0 |

47 项包含原来的 29 项。新增覆盖音乐创建、空歌词、时长、uint64 seed、状态、资产选择、URL 拒绝、MP3 校验、Range 200/206/416、健康隔离，以及图片 Range 仍返回完整内容。当前 JSON 解析器接受 `NaN` 和 `Infinity`，Studio 对它们返回 422，不向上游发请求。

## 浏览器

在 `127.0.0.1:8877` 用本仓库代码加假上游执行。假上游不访问 8090、GPU 或 104。播放用的是本地生成的 1 秒正弦波 MP3（8611 字节），不是模型成片。

| 项 | 结果 |
|---|---|
| B01 桌面音乐模式 | 通过。1920px 下试听区在左（380px），对话在右；健康为「图片在线 · 视频在线 · 音乐在线」。切回图片后布局恢复为纵向，分辨率为 1024/2048 |
| B02 窄屏 | 通过。390px 测量 `scrollWidth - clientWidth = 0`，试听区隐藏，播放器在对话卡中，歌词和时长可操作 |
| B03 时长 | 通过。15 秒请求体为 `max_duration: 15.0`。`nope` 不提交。90 秒弹出「超过 60 秒的最大时长尚未真实验证…」，取消后没有 POST，输入保留 |
| B04 64 位 seed | 通过。`9007199254740993` 与 `18446744073709551615` 在上游是 JSON 整数，历史里是同文案字符串 |
| B05 重复提交和切模态 | 通过。同一次提交里连续 `requestSubmit()` 只产生一个音乐任务，按钮在提交中禁用。之后提交 2048 图片，请求只有 `model/prompt/size`，原音乐记录仍是 `t2m` |
| B06 刷新 | 通过。刷新后原任务编号还在，假上游没有新的创建请求 |
| B07 播放 | 通过页面行为。只有一个 `<audio controls preload="metadata">`，初始暂停。测试调用播放约 0.2 秒后暂停在 0.463 秒，7 秒轮询后时间和地址不变。下载链接是同源 `download=1`。`Range: bytes=0-1` 返回 206、`audio/mpeg`、`Content-Range: bytes 0-1/8611`、2 字节 |
| B08 失败和断网 | 通过。失败显示「音乐未完成」，`needs_review` 显示「已停止查询，不会自动重新提交」。查询连续失败时显示「暂时无法查询」，恢复后变成已完成，创建请求仍是一次 |
| B09 旧历史 | 通过。注入的图片 `1111…` 和视频 `2222…` 能预览；`null` 和非法 id 被跳过，其余记录还在。歌词里的 `<b>` 和 `<script>` 按文本显示 |
| B10 请求边界 | 通过。资源请求都在 `127.0.0.1:8877`，没有 8090、8189、8190、8191、8089 或 `signature=` |

B03 的确认框是页面调用 `window.confirm`。自动化把这个函数替换成记录文案并返回 false，没有点击操作系统对话框。

## 明确未执行

| 项 | 状态 |
|---|---|
| 104 SSH、部署、重启 8088 | NOT RUN |
| 真实 GPU / Music3 模型生成 | NOT RUN |
| 人工试听模型成片 | NOT RUN |
| 30/60/360 秒真生成 | NOT RUN |
| 图片 1024、视频 T2V 的 104 重跑 | NOT RUN。本地 mock 覆盖了 2048 图片请求和旧视频预览 |

## 104 操作者下一步

Review 并提交推送后，按 `docs/deployment-104.md` 的「Music3 升级」执行。只使用 `h3-video-studio` 的 `STUDIO_PYTHON`，只重启 8088。健康检查要分别看 image、video、music。页面用 15 秒、指定曲风和歌词做一次生成，刷新后应是同一个任务编号。播放和下载后再用 `Range: bytes=0-1` 检查 206。不要把 360 秒写成已测能力。失败时按该节回退 Studio，不要恢复 8089，也不要停止 8090、8189、8190。
