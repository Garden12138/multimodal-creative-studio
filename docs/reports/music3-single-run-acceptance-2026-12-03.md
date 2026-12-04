# MiniMax-Music3 单次真实生成验收

日期：2026-12-03  
范围：通过 `http://192.168.10.104:8088` 的音乐工作台提交一次真实生成。没有改代码、配置、模型或工作流，没有重启服务，没有删除历史，没有提交或推送。

## A. 环境信息

| 项 | 结果 |
|---|---|
| 本机仓库分支 | `feature/user-auth-history` |
| 本机 Git SHA | `3134c8ac9ebc68e4d92611a213e126ab117f511e` |
| 104 上实际运行的 Git SHA | 未核对。本机没有可用的 104 SSH 登录 |
| Studio | `GET /api/health` 返回 200。web、inference 都是 `ok`，image、video、music provider 都是 `ok`。响应来自 uvicorn |
| Inference API | `GET http://192.168.10.104:8090/v1/health` 返回 401。服务在应答，本次没有使用密钥，也没有直接创建任务 |
| 35 ComfyUI | `GET http://192.168.10.35:8191/system_stats` 返回 200。ComfyUI `0.33.0`，Python `3.11.18`，PyTorch `2.7.1+cu118` |
| GPU | `system_stats` 报告 `NVIDIA GeForce RTX 2080 Ti`，显存总量 `23227203584` 字节。生成前空闲 `22676701184` 字节 |
| 启动参数 | 按本次任务记录为 `--listen 0.0.0.0 --port 8191 --disable-dynamic-vram --disable-async-offload`。没有读取进程命令行，也没有重启 |
| ComfyUI 日志 | 路径按任务记录为 `~/ai-services/minimax-music3/logs/comfyui-8191.log`。`bj-ai` 和 `andy` 公钥登录 35 都被拒绝，日志文件没有读到 |
| GPU 命令 | `nvidia-smi` 没有执行。显存变化来自 ComfyUI `/system_stats` |

浏览器打开时停在登录页。使用上次验收留下的账号 `qa-v31-1203a` 从登录页进入，没有新建账号。

代码契约与本次页面一致：曲风写入提示词，提交为 `caption`；歌词留空则 `lyrics` 为空字符串；时长按钮 `15` 变成 `max_duration: 15`；种子留空则请求不带 `seed`。模型名由后端固定为 `MiniMax-Music3`。

## B. 测试参数

提交前页面值为：

- caption：`Japanese city pop, warm analog synthesizers, upbeat bassline, crisp drums, nostalgic 1980s Tokyo night atmosphere, catchy instrumental melody.`
- lyrics：空
- max_duration：15，按钮「15 秒」处于按下状态，自定义时长为空
- seed：空，请求省略种子

只点击了一次「生成音乐」。页面只发出一次 `POST /api/generate/music`，返回 202。

## C. 真实任务记录

| 项 | 值 |
|---|---|
| task_id | `57e7b93427e746a3bdde5c88fb086888` |
| Studio 提交 | 2026-12-03T08:48:26Z，HTTP 202，状态先为 `queued` |
| ComfyUI 开始 | 2026-12-03T08:48:27Z，`execution_start` |
| ComfyUI 完成 | 2026-12-03T08:54:22Z，`execution_success` |
| Studio 完成 | 2026-12-03T08:54:29Z 查询为 `succeeded`，`file_ready=true` |
| 最终状态 | succeeded |
| ComfyUI prompt_id | `01887931-af05-4159-b7c0-c89ae7b6fb33` |
| 输出文件 | `inference_57e7b93427e746a3bdde5c88fb086888_00001.mp3`，位于 ComfyUI `output/audio` |
| Studio 文件 | HTTP 200，`audio/mpeg`，389168 字节，文件头是 `ID3` |
| 浏览器时长 | 14.988 秒，页面显示「浏览器时长 0:14」 |

Studio 在约 40 毫秒内从 `queued` 变为 `running`，之后保持同一个 task_id，直到成功。

## D. 推理过程

生成前 ComfyUI 队列为空，历史条数为 0。提交后队列中出现上述 prompt，运行数 1、等待数 0。空闲显存从约 22.7GB 降到约 10.7GB，最低一次采样是 `10778594028` 字节。完成后队列回到 0。完成后空闲显存仍是 `10698745110` 字节，模型看起来留在显存里。

这次 prompt 包含 12 个节点，缓存节点数是 0：

- `MiniMaxMusic3TextEncode`
- `KSampler`
- `UNETLoader`
- `CLIPLoader`
- `VAELoader`
- `VAEDecodeAudio`
- `VAEDecodeAudioTiled`
- `EmptyMiniMaxMusic3LatentAudio`
- `SaveAudioAdvanced`
- `SeedNode`
- `ConditioningZeroOut`
- `ComfySwitchNode`

ComfyUI 历史状态只有 `execution_start`、`execution_cached`、`execution_success`。没有逐节点的 executing 记录，因此不能从日志写出 Text Encode、DiT 和 VAE 各自的开始时间。缓存列表为空，状态是 `success`，并写出了上面的 MP3。

历史状态里没有 `execution_error`，也没有 `_v_block`、CUDA 初始化失败或 CUDA Out Of Memory 文本。服务器日志文件本身没有读到，所以这个结论只覆盖 ComfyUI 历史接口返回的状态，不覆盖 `comfyui-8191.log` 全文。

## E. Studio 验收

| 检查 | 结果 |
|---|---|
| 任务提交 | 一次 202，得到上述 task_id |
| 任务状态 | `queued`，随后 `running`，最后 `succeeded` |
| 文件状态 | `file_ready=true` |
| 音频文件 | 200，`audio/mpeg`，非空，文件头为 ID3 |
| 播放器 | `<audio>` 的 `readyState` 为 4。调用播放后未暂停，`currentTime` 前进到 0.023 秒，时长 14.988 秒 |
| 下载 | 同一资源加 `download=1` 返回 200、`audio/mpeg`、389168 字节，文件头同样是 ID3 |
| 历史 | 当前账号音乐历史从 0 变为 1，页面显示这条任务 |
| 刷新 | 刷新后仍是 `qa-v31-1203a`。切回音乐后仍是这一条，状态「已完成」，播放器再次读到 14.988 秒 |
| 重复生成 | 整个过程只有一次生成请求。刷新和轮询没有产生第二个 task_id |

没有删除这条历史，也没有调用上游删除接口。

## F. 最终结论

PASS

这一次 Music3 通过现有 Studio V3.1 工作台生成了可播放、可下载的 MP3，刷新后历史仍在。

## 仍未验证的项目

1. 35 的 `comfyui-8191.log` 没有读到，`nvidia-smi` 没有执行。异常判断来自 ComfyUI 历史接口和 `/system_stats`。
2. 历史接口没有逐节点事件，Text Encode、采样和 VAE 没有单独的时间记录。
3. 104 上正在运行的 Git SHA、Conda 环境和 ComfyUI 进程命令行没有从服务器复核。
4. 任务完成后显存没有回到生成前的空闲值。本次没有据此重启服务。
