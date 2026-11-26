# M1.5 ColorGame 运行时资源侦察报告

**已确认 ColorGame 使用 Cocos Creator 3.8.5。** 本次采集获得了可直接解码的图片、音频，以及包含场景、Prefab、SpriteFrame、Spine 和 Mesh 的发布数据。已经从图集裁出两张 SpriteFrame，并恢复一份 Spine 骨骼、图集描述和纹理样例。采集覆盖了本次会话实际加载的文件。五个 Bundle 的导入文件均能按版本索引定位，原生资源有 **79 / 715** 个版本记录可在本地定位。

原始数据为 `2026-11-26-174251.har` 和 `2026-11-26-174351-raw/`。HAR 由 Fiddler 6.1.0.0 导出，记录时间为 2026 年 11 月 26 日 17:34:17 至 17:36:43（UTC+8）。下文中的 `197/` 和 `annin/` 路径相对于 Raw 下的 `casino-wbgame.jiligames.com/`。

## HTTP 请求、正文和加载顺序

HAR 共有 **275 条**记录，涉及 **26 个主机**。其中有 43 个 CONNECT、205 个 GET、26 个 POST 和 1 个 OPTIONS。去掉 CONNECT 后有 **232 条**，包含 224 个 HTTP 200、3 个 HTTP 204、4 个 HTTP 302 和 1 个 HTTP 101，未出现 4xx、5xx 或状态为 0 的请求。HTTP 状态统计以本次导出中的记录为准。

| 来源 | HAR 总记录 | 去掉 CONNECT | Raw 文件 | Raw 字节 |
| --- | ---: | ---: | ---: | ---: |
| 官网 `jiligames.com` 和 `wbgame.jlfafafa3.com` | 47 | 41 | 40 | 2,007,598 |
| 游戏客户端 `casino-wbgame.jiligames.com/197/` | 72 | 72 | 72 | 8,365,860 |
| 共用包 `casino-wbgame.jiligames.com/annin/` | 27 | 27 | 27 | 5,112,963 |
| 同 CDN 的语言、图标等支撑资源 | 18 | 17 | 17 | 423,781 |
| 游戏服务主机 | 20 | 16 | 13 | 1,075 |
| 浏览器和其他网页流量 | 91 | 59 | 49 | 50,465,496 |
| **合计** | **275** | **232** | **218** | **66,376,773** |

去掉 CONNECT 后，81 条记录带 Base64 字段，107 条带文本字段，44 条有正数的 `content.size` 但无 `content.text`。含 CONNECT 时 Base64 计数为 124。232 条中有 175 条包含非空正文，其中 170 条在按文本编码重建或按 HTTP 内容编码解压后，长度与声明一致。另有 5 条是浏览器后台下载的 CRX，HAR 把二进制写成了含替换字符的文本，无法据此还原原字节。

主要 MIME 分布为 PNG 44、JSON 43、MP3 33、WebP 25、JavaScript 27（`text/javascript` 23 加 `application/javascript` 4）、HTML 18、CSS 4、ZIP 3、WASM 2。每个 MIME 与主机的条数、正文总量、最小和最大大小保存在 [采集统计](inspector-output/m15-runtime/capture-summary.json)。[时间线 CSV](inspector-output/m15-runtime/har-timeline.csv) 按请求开始时间排序，保留 HAR 原条目编号，省略查询值、会话路径标识、请求和响应头内容。

| 当地时间 | HAR 条目 | 请求与阶段 |
| --- | ---: | --- |
| 17:34:41.491 | 41 | 官网 `/PlusIntro/197` 返回页面外壳 |
| 17:34:42.014–42.269 | 67、85 | 试用入口及登录跳转，两个 HTTP 302 |
| 17:34:42.526 | 94 | 游戏客户端 `197/index.html` |
| 17:34:42.729–43.070 | 109、113 | 引擎 `cc.31b9c.js` 与 `settings.cfc78.json` |
| 17:34:43.151–43.459 | 120、121、123、127 | Meshopt、Spine WASM，以及 `internal`、`main` 索引 |
| 17:34:43.797–44.765 | 134、135、145、146、152、156 | 预加载共享包、游戏 Bundle、共享 Bundle 和合并导入 JSON |
| 17:34:44.865 起 | 157、165、196 等 | 请求本局所需 WebP、PNG、MP3 等原生文件 |

## Raw 文件、完整性和数据映射

Raw 共有 **218 个文件、63.30 MiB**。逐个读取文件头、结合已映射的 MIME 和完整内容分类，并计算 SHA256。JSON 校验采用完整解析，部分第三方 JSON 带有防 XSSI 前缀，识别时跳过前缀，哈希仍覆盖源字节。扩展名和 MIME 是分类线索，格式签名和实际解码结果用于确认。暂未识别的背景二进制仅记录文件头和 MIME。

| Raw 文件类别 | 文件数 | 字节 | 验证 |
| --- | ---: | ---: | --- |
| 图片 | 74 | 3,385,840 | 72 个位图通过 Pillow 校验与解码，2 个 SVG 通过 XML 解析 |
| 音频 | 33 | 1,323,245 | 均为 MP3，全部通过 FFprobe 和 FFmpeg 完整解码，时长约 0.169–47.543 秒 |
| JavaScript | 23 | 10,764,848 | 脚本文本特征与 MIME |
| JSON | 45 | 3,601,185 | 全部通过完整解析 |
| 字体 | 3 | 201,928 | OTF 或 WOFF2 文件头 |
| 归档 | 12 | 37,326,314 | 含 3 个 CRC 验证通过的游戏 ZIP，以及 9 个后台 CRX、XZ 或 gzip |
| HTML 和 CSS | 9 | 839,962 | 文本结构或响应 MIME |
| 其他已识别 | 18 | 8,933,408 | 含 WASM、Protobuf 和短文本。2 个 WASM 均通过结构校验 |
| 未知二进制 | 1 | 43 | `www.gstatic.com/ohttp_gateway/hpke_public_keys/v1/sbc_prod`，MIME 为 `application/ohttp-keys` |

Raw 中未识别到独立视频、KTX、ASTC、DDS 或 GLB 文件。图集、骨骼和 3D 网格实际存在于 Cocos 导入数据、WebP 纹理和 ZIP 成员中，详见后续章节。位图尺寸、色彩模式、是否含透明通道以及是否存在透明像素可按行核对。[Raw 文件清单](inspector-output/m15-runtime/raw-inventory.csv)

- **映射依据。** 优先比较同主机的正规化路径和 SHA256。部分 Fiddler 同名文件带 `[n]` 后缀，比较时按路径归组并用正文哈希或声明大小定位。HAR 无可比正文时使用唯一的路径与大小匹配。共 169 条正文与 Raw 的 SHA256 一致，其中 3 条在按响应头做 Brotli 或 gzip 解压后确认一致。其余有文件映射的 49 条中，44 条的 HAR 缺正文，5 条的 HAR 文本转换损坏了后台 CRX。全体 218 个 Raw 文件均找到相应 HAR 记录。
- **HAR 有内容、Raw 缺实体。** 条目 67 的官网试用入口 HTTP 302 带 183 字节正文，Raw 没有对应文件。9 个空响应单列。当前没有发现游戏 CDN 的静态文件记录在 Raw 中缺失。
- **Raw 补齐游戏资源。** 游戏 CDN 的 116 条非 CONNECT 响应中，88 条在 HAR 和 Raw 正文一致，28 条在 HAR 缺正文。缺失项均有 Raw 路径和长度佐证，包括条目 121 的 Spine WASM、146 的 `game.79cce.zip`、151 的 `annin.86d42.zip`、157 的 WebP 和 196 的 MP3。条目 120 的 Meshopt WASM 在 HAR 中是 1,910 字节的 Brotli 编码正文，解压为 4,895 字节后与 Raw 哈希吻合。
- **体积差异。** HAR 文件为 19.93 MiB，其中非 CONNECT 的正文按记录编码还原后约有 16.22 MiB。Raw 为 63.30 MiB。HAR 缺正文的响应按声明大小合计 49,852,883 字节，其中后台流量占 45,286,038 字节，包括两个 Optimization Guide 大文件（33,619,428 与 2,746,896 字节）及一个 8,706,818 字节的 Safe Browsing 数据响应。仅后台文件就占 Raw 总体积的 76.0%。HAR 文件还包含网络元数据和 Base64 文本开销。导出器省略正文的具体规则未知。
- **重复与损坏。** Raw 有 4 组同 SHA256 文件，超过首份的副本为 17 个，共 315 字节，主要是轮询和版本响应。游戏 ZIP 内按成员内容另有 6 个重复副本。已做完整解码、JSON 解析或 CRC 校验的游戏文件未检出截断。无法以路径和长度独立证明未做格式校验文件的内容完整性。[重复文件索引](inspector-output/m15-runtime/raw-duplicates.json) · [共用时间线与映射](inspector-output/m15-runtime/har-timeline.csv)

## Cocos 版本、Bundle 和序列化结构

`197/src/settings.cfc78.json` 的 `CocosEngine` 值是 `3.8.5`。`197/cocos-js/cc.31b9c.js` 中导出的 `VERSION` 同样是 `3.8.5`，并赋给 `CocosEngine` 与 `ENGINE_VERSION`。设置文件列出 `projectBundles = [internal, main, game]`、对应构建版本、`main` 预加载项和启动场景 `db://assets/Game.scene`。原项目的 Creator 编辑器构建号和自定义引擎分支未知。

五个 Bundle 的本地结构符合 Cocos 3.8 发布形式。每个有 `config.<版本>.json`、`index.<版本>.js` 及版本化的 `import/` 数据。游戏主包与两个共用包还含 ZIP。索引可解析出压缩 UUID、逻辑路径、资源类型、依赖 Bundle、转向记录、合并包成员和导入/原生版本。本地匹配以 UUID、版本和同 Bundle 的路径为依据，搜索范围包括 Raw 文件和本地 ZIP 成员。计数单位为版本索引记录，关联资源和重用文件可能对应多个序列化对象。[Cocos Bundle 文档](https://docs.cocos.com/creator/3.8/manual/en/asset/bundle.html) · [构建结构](https://docs.cocos.com/creator/3.8/manual/en/editor/publish/build-guide.html) · [3.8.5 UUID 解码实现](https://raw.githubusercontent.com/cocos/cocos-engine/v3.8.5/cocos/core/utils/decode-uuid.ts)

| Bundle | 索引版本与依赖 | UUID 数 | 地址条目 | 合并数据段 | 导入已匹配 | 原生已匹配 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `internal` | `593e5` | 29 | 28 | 28 | 1 / 1 | 0 / 0 |
| `main` | `0539f` | 15 | 3 | 14 | 1 / 1 | 2 / 2 |
| `game` | `79cce`，依赖 `internal`、`main` | 1,019 | 982 | 985 | 17 / 17 | 54 / 127 |
| `annin_loading` | `02668`，依赖 `internal` | 95 | 74 | 85 | 9 / 9 | 3 / 22 |
| `annin` | `86d42`，依赖 `internal` | 1,863 | 1,744 | 1,824 | 90 / 90 | 20 / 564 |
| **合计** | | | | | **118 / 118** | **79 / 715** |

- **场景和 Prefab。** `197/assets/main/config.0539f.json` 的 `scenes` 注册了 `db://assets/Game.scene`。`197/assets/main/import/05/05ad63242.4ddfa.json` 内有 `cc.SceneAsset`、`cc.Scene`、`cc.Node` 和 `cc.Prefab`。游戏主包 `197/assets/game/import/04/045efdfab.21746.json` 含 `cc.Prefab`、`cc.SpriteAtlas`、`cc.SpriteFrame`、`sp.SkeletonData` 和 `cc.Mesh` 的序列化类表。
- **图集和 SpriteFrame。** 从合并 JSON 中找到 1,250 条带名称、矩形与旋转标志的 SpriteFrame 数据段，其中 493 条可用本次文件直接定位本地纹理。这个数量按数据段计，包含可能的复用。其余可能需要未采集的原生文件或更完整的依赖解析。`game` 配置自身有 27 个 `cc.SpriteAtlas` 和 694 个 `cc.SpriteFrame` 路径条目。 [SpriteFrame 官方格式说明](https://docs.cocos.com/creator/3.8/manual/en/asset/sprite-frame.html) · [逐帧关系索引](inspector-output/m15-runtime/sprite-frame-index.csv)
- **ZIP 和 CCON。** 三个游戏 ZIP 共 130 个成员，解包大小合计 2,643,005 字节。全部采用 Deflate，成员加密标志均为 0，CRC 全部通过。113 个 `.cconb` 都有 `CCON` 魔数和版本 1，声明长度、JSON 与二进制块边界可读，均识别为 `cc.AnimationClip`。例如 `game.79cce.zip!import/0a/0abf3f2b-c35e-4880-9b05-a303eb548154.d2402.cconb` 是 `Tools_In`。共享包 ZIP 内的 3 个 plist 含 `maxParticles`、`spriteFrameUuid`，识别为粒子配置。[Cocos 3.8.5 CCON 实现](https://raw.githubusercontent.com/cocos/cocos-engine/v3.8.5/cocos/serialization/ccon.ts) · [ZIP 成员清单](inspector-output/m15-runtime/zip-member-inventory.json)
- **Spine。** 11 个骨骼原生二进制的结构化头部均为 `3.8.99`。合并 JSON 有 `_atlasText`、纹理引用及可对齐的骨骼 UUID。8 组已有骨骼、图集文本和本地纹理，包含游戏包的全部 7 组和 `annin` 的 `FX_Collect`。共享包的 `PropCard`、`PropCard_Wheel`、`PropCard_Compliment` 对应骨骼与图集文本已找到，当前未能定位所指的本地纹理。[Spine 3.8 二进制读取实现](https://raw.githubusercontent.com/EsotericSoftware/spine-runtimes/3.8/spine-libgdx/spine-libgdx/src/com/esotericsoftware/spine/SkeletonBinary.java) · [骨骼与网格证据](inspector-output/m15-runtime/spine-and-mesh-evidence.json)
- **3D。** 游戏包中 `Dice_01`、`Chest`、`Chest_2` 的 `cc.Mesh` 声明包含 `encoded: true`、`quantized: true`、顶点块和索引块。三个 UUID 均匹配 ZIP 中的原生 `.bin`，声明的块端点均在文件长度内。骰子的例子是 `game.79cce.zip!native/33/336cf5ee-416b-4182-a0eb-2116be729a5f@80b98.700a6.bin`，端点为 2,928 字节。该标志对应 Cocos 的 Meshopt 解码路径，采集还包含其 WASM。此阶段验证了缓冲区对应关系，网格几何未做解码验证。[Cocos 3.8.5 网格解码实现](https://raw.githubusercontent.com/cocos/cocos-engine/v3.8.5/cocos/3d/assets/mesh.ts#L1400)

本次确认的压缩或编码包括 HTTP Brotli/gzip、ZIP Deflate、WebP/AVIF、标准 CCON 以及 Meshopt。已检查的游戏 ZIP、资源正文和合并序列化数据未见资源加密证据。自定义资源容器仍为未知。没有独立 GPU 压缩纹理的本地证据。[Bundle 证据](inspector-output/m15-runtime/cocos-evidence.json) · [逐版本本地覆盖](inspector-output/m15-runtime/bundle-version-coverage.json)

## 最小恢复实验

1. **图片和透明像素。** 游戏 CDN 共 43 个位图全部可解码，其中 37 个含实际透明像素。`197/` 与 `annin/` 的 29 个图片中，23 个含实际透明像素。缩略图总览覆盖游戏 CDN 的 43 张图，包括骰子贴图、箱子贴图、界面图集、背景和按钮。序号可在索引中查回 Raw 路径。[缩略图总览](inspector-output/m15-runtime/game-contact-sheet.png) · [缩略图索引](inspector-output/m15-runtime/game-image-index.csv)
2. **从图集中裁图。** 沿 `game` 合并包的数据段依赖定位到 Texture2D `182e4f276@6c48a`，再以 ImageAsset `182e4f276` 和原生版本定位到 `197/assets/game/native/18/182e4f276.7d799.webp`。按两个未旋转 SpriteFrame 的原始矩形保存 PNG，获得 36 × 415 的 `JPlist_bg_black` 和 123 × 49 的 `FNT_JPlist_data_0`。[背景条样例](inspector-output/m15-runtime/samples/JPlist_bg_black.png) · [字符贴图样例](inspector-output/m15-runtime/samples/FNT_JPlist_data_0.png)
3. **恢复一组 Spine 数据。** `FX_Win` 对应 `game.79cce.zip!native/ca/caee8173-d452-4646-a90e-f0a1585ac588.c8e8f.bin`。保留骨骼原字节作为 `.skel`，从合并 JSON 材料抽出图集正文，沿纹理依赖取得原生 WebP 并导出为图集指定的 PNG 名，像素尺寸与图集声明的 831 × 831 一致。图集含 59 个区域。此次校验覆盖三份文件的配对、尺寸和版本，动画播放尚未验证。[骨骼](inspector-output/m15-runtime/samples/FX_Win.skel) · [图集文本](inspector-output/m15-runtime/samples/FX_Win.atlas) · [纹理](inspector-output/m15-runtime/samples/ColorGame_Bet.png)
4. **音频和配置。** `Light_Close` 的音频由逻辑路径、UUID 和原生版本定位，复制后保留 MP3 原字节。全部 33 个 MP3 的采样率、声道和时长已写入 Raw 清单。设置 JSON、Bundle 配置、合并 JSON、以及本地化 `/lang/0197/en-us.json` 都可读取结构。[Light_Close 样例](inspector-output/m15-runtime/samples/Light_Close.mp3) · [Raw 清单](inspector-output/m15-runtime/raw-inventory.csv)

**可行性结论。** 现有文件足以整理启动阶段美术和音频、按名称恢复部分 UI 切片，并建立场景、Prefab、骨骼和网格的资源关联。完整美术库尚未覆盖，`game` 本身还有 73 个原生版本记录无法在本地定位，`annin` 还有 544 个。已取得的数据来自 Web 发布包，尚不足以验证原编辑工程的可恢复性，也未验证客户端的独立运行。

## 复跑

两个一次性脚本读取本地采集数据，生成的工件集中在 `inspector-output/m15-runtime/`。本次运行使用 Python 3.10.11、Pillow 11.3.0、Node.js 24.14.0 和 FFmpeg 8.0.1。需要在 PATH 上可用的 `node`、`ffprobe` 和 `ffmpeg`。

```powershell
python -m tools.m15_capture_analysis .\2026-11-26-174251.har .\2026-11-26-174351-raw .\inspector-output\m15-runtime
python -m tools.m15_cocos_evidence .\2026-11-26-174351-raw .\inspector-output\m15-runtime
```

验收时重新计算了 218 个 Raw 文件的 SHA256，核对了 275 条时间线记录、43 张缩略图索引，以及恢复的 Spine 骨骼源字节和纹理像素。现有 WebResourceInspector 测试套件复跑通过 27 项。
