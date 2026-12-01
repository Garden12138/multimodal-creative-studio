# Studio V3 发布收尾

结论：代码、本地自动化和人工试听已经完成。页面验收保持 **PASS_WITH_LIMITATIONS**。功能已并入 `main`。本报告进入 `main` 之后创建 Tag `v3.0.0` 和对应 GitHub Release。

本轮没有重新部署 104，也没有再提交 GPU 任务。

## 1. 交付概览

Studio V3 已包含图片、视频、音乐三种生成模式。

- 图片继续使用原有 Inference API：`POST /api/generate/image`，尺寸仍是 1024 与 2048。
- 视频继续使用原有 Inference API：文生、图生、首末帧，时长仍是 5 秒。
- 音乐通过 Native Inference API `v1.1.0` 的文生音乐路由接入。模型由服务端固定为 `MiniMax-Music3`。浏览器提交 caption、lyrics、max_duration 和可选 seed；Studio 异步创建任务，再查询状态、校验 MP3 并提供下载。
- 结果卡使用原生音频控件。播放、暂停、拖动和下载已在 104 页面验收。用户随后完成了扬声器试听。
- 三种历史分别保存在 `studio.v3.history.image`、`studio.v3.history.video`、`studio.v3.history.music`。打开页面时把 `studio.v2.history` 按模态拆入新键，旧键保留。每种最多 30 条。
- 左侧试听栏已去掉。三个工作台都是顶栏、对话和底部输入。

没有修改 `multimodal-inference-api`，没有改 104 的服务配置，也没有改已经通过验收的页面行为。

## 2. 人工验收

页面证据在 `docs/reports/studio-v3-final-acceptance-2026-12-01.md`，截图在 `docs/acceptance/2026-12-01/`。截图没有替换。

- 音乐试听：**PASS**。用户已实际试听任务 `82212e1db87a44df8916fead4be387a9`。音频可以播放，试听没有发现明显问题。
- 图片历史：**PASS**。Cursor 内置浏览器里有两张 2026-11-16 的图片，只出现在图片工作台。
- 视频历史：**PASS**。同一浏览器里有三条 2026-11-16 的视频，只出现在视频工作台。
- 音乐历史：**PASS**。生成前为 0 条，生成后只有上述一条音乐，没有混入图片或视频。
- Cursor 与 Chrome：两套浏览器存储相互隔离。Chrome 看不到 Cursor 里的记录是正常现象，不是数据丢失。不实现同步，不迁移，不为此改代码。原先的待确认项已关闭。

## 3. 自动化验收

2026-12-01 17:54，仓库 `.venv`，Python 3.10。全部是本地 mock，不是 104 真生成。

| 命令 | 结果 | exit |
|---|---|---|
| `.venv/bin/python -m pip check` | `No broken requirements found.` | 0 |
| `.venv/bin/python -m unittest discover -s tests -t .` | `Ran 52 tests in 0.964s`，`OK` | 0 |
| `.venv/bin/python -m compileall -q studio app.py tests scripts/prepare_env.py` | 通过 | 0 |
| `node --check studio/history_store.js` | 通过 | 0 |
| `bash -n scripts/start.sh` | 通过 | 0 |
| `bash -n scripts/stop.sh` | 通过 | 0 |
| `bash -n scripts/status.sh` | 通过 | 0 |
| `bash -n scripts/lib.sh` | 通过 | 0 |
| `git diff --check` | 通过 | 0 |
| Markdown 相对链接 | 检查 34 个，缺失 0。仓库没有现成链接检查器，这次用一次性脚本核对 | 0 |

unittest：**通过 52，失败 0，跳过 0**。输出末尾是 `OK`，没有 `skipped`。有一条原有的 Starlette `httpx` 弃用警告，测试没有失败。

音乐夹具 SHA-256 为 `5335d78c2bd291c92ce5c47f171a98e843d0e0c2c7e0719092bfe07e1f0fd373`，44 字节，由 `tests/test_music.py` 对照 `tests/fixtures/music_contract.json`。当前仓库没有 `workflows/` 和 `check_workflows.py`。Studio 不携带 ComfyUI workflow，所以没有 workflow 文件可校验。

## 4. 104 真实环境

104 上的 Studio 部署和页面验收发生在本收尾之前。用户确认部署的业务提交是 `62c28ae`。当时健康检查里 web、inference、image、video、music 均为 ok。真实音乐只新生成了一条。图片和视频复用了 2026-11-16 的已完成任务。

本轮没有 SSH，没有重启 8088，没有读取服务器 Git SHA，也没有再跑 GPU。不能把本轮写成另一次 104 验收。

## 5. 代码审查

审查范围是 `1fc5083..d73e16e` 的 Studio V3 变更，并核对了图片、视频路由仍按原契约工作。

- 图片和视频的创建、查询、下载保持原样。图片请求带 Range 时仍返回完整 200。
- 音乐创建、查询、MIME、大小、SHA-256、相对签名地址和单段 Range（200 / 206 / 416）与规格一致。
- 三种历史只存在各自的 `localStorage` 键。刷新后按任务编号再向 Studio 查询。代码没有假设 Chrome 与 Cursor 共用存储。
- 没有真实 API Key、调试残留或临时媒体文件进入提交。`multimodal-creative-studio-spec-v1/` 仍未跟踪，没有纳入发布。
- 没有发现必须先修复才能发布的功能缺陷。实现记录里的旧测试数字保留为当时记录，并已指向最终验收报告。

## 6. Git 交付

| 项 | 值 |
|---|---|
| 仓库 | `Garden12138/multimodal-creative-studio` |
| 开发分支 | `feature/music3-integration` |
| 验收收尾提交 | `d73e16e9456275b00c05187212f64d4b83976206` |
| 功能合并提交 | `a7399b4d002a444763006e71e84b70b4e101ae5d` |
| 功能 PR | https://github.com/Garden12138/multimodal-creative-studio/pull/2 |
| 收尾 PR | https://github.com/Garden12138/multimodal-creative-studio/pull/3 |
| 版本文件 | 无。仓库没有 `__version__` 或版本号文件，因此没有改版本号 |
| Tag | `v3.0.0`。此前没有任何 Tag。V2 只通过 PR #1 进入 `main`，没有版本序列可递增。本次按 Studio V3 这个产品里程碑打第一个 Tag |
| Release | https://github.com/Garden12138/multimodal-creative-studio/releases/tag/v3.0.0 |
| GitHub Actions | 仓库没有 workflow。PR #2 的检查列表为空，`mergeable` 为 `MERGEABLE` |
| 分支保护 | `main` 没有保护规则，也没有 ruleset，没有要求人工 Review |

Tag 打在本报告进入 `main` 之后的 `main` HEAD。Tag 提交用 `git rev-parse v3.0.0` 核对，不在创建前把尚未产生的 SHA 写进文件。

## 7. 剩余限制

- 104 上只有一条真实音乐。播放第二条时暂停第一条没有在真实环境执行。
- 没有独立读取 104 上的 Git SHA。
- 本次发布没有新生成图片或视频。图生视频和首末帧的新 GPU 任务没有重跑。
- 超过 60 秒的音乐时长只提示风险，不表示 360 秒已经实测。
- 音乐 Range 每次都可能重新下载整段 MP3。
- 旧的合计 30 条上限已经挤掉、因而不在 `studio.v2.history` 里的记录，页面无法恢复。推理服务没有任务列表。

Chrome 与 Cursor 的历史互不可见不是剩余缺陷。

## 8. 最终结论

- 代码验收：通过。没有为发布再改业务代码。
- 自动化验收：通过。52 通过，0 失败，0 跳过。
- 人工验收：试听通过；Cursor 内置浏览器中的图片、视频、音乐历史通过。
- 页面验收：PASS_WITH_LIMITATIONS。未执行的三项仍不是 PASS。
- 正式发布：功能已在 PR #2 进入 `main`。本报告由 PR #3 进入 `main`，随后创建 `v3.0.0` 与 GitHub Release。
