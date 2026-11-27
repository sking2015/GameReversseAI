# M2 Cocos 发布资源解析与恢复报告

CocosAssetRecovery 已用 ColorGame 的两份 HAR 和一份 Raw Files 完成本地验收。工具按 SHA256 入库，解析 Cocos 3.8 发布资源，恢复美术与音频，并输出 Scene、Prefab 和动画结构。现有采集可恢复 **493 个 SpriteFrame、44 张源图片和 33 个音频文件**。全 Bundle 的原生版本覆盖为 **79 / 715**。

## CLI

在项目根目录使用 Python 3.10 或更新版本。处理带 Brotli 编码的 HAR 正文时，需要 PATH 上可用的 Node.js。输入为已授权的本地文件，输出目录需位于 Raw 目录之外。

```powershell
python -m pip install -r requirements.txt
python -m cocos_asset_recovery --raw 'capture-a=2026-11-26-174351-raw' --har 'capture-a=2026-11-26-174251.har' --raw-host casino-wbgame.jiligames.com --har-host casino-wbgame.jiligames.com --primary-bundle game --recover-unindexed --out .\inspector-output\m2-recovery
python -m pytest -q --basetemp .m1-pytest-m2
```

HAR 从本地证据提供。以上命令使用与 Raw 同批的 HAR。下文两批数据的统计来自之前的验收，当时另传了 `--har 'capture-b=2026-11-26-180245.har'`。

`--raw BATCH=目录` 和 `--har BATCH=文件` 均可重复。命令行上批次首次出现的顺序决定累计覆盖的比较次序。跨次运行时重传参与比较的批次，输出目录中的内容存储会复用已校验的 SHA256。`--raw-host` 用于以域名为顶层目录的捕获，直接分析本地发布目录时可省略。显式传入 `--recover-unindexed` 可从选定输入另存无法关联 Bundle 的媒体。

## 多批次与依赖图

第一批包含 Raw 与旧 HAR，共取得 239 个唯一内容哈希，对应 246 个位置与内容组合。第二批新增一个哈希，对应有效的 `headIcons/108.png`。第二批另有 8 个新增头像请求缺少正文。累计 Import 和 Native 版本命中数分别为 118 和 79。

清单中的 SHA256 可以回查原始文件路径、HAR 条目，或 ZIP 容器哈希及成员名。同一位置若存在不同正文会保留多个候选。缺失清单记录 HAR 缺正文的条目和可用的替代副本。[资产清单](inspector-output/m2-recovery/asset-manifest.json) · [批次增量](inspector-output/m2-recovery/batch-delta.json) · [缺失和未匹配资源](inspector-output/m2-recovery/missing-assets.json)

工具按配置读取逻辑路径、类型、版本、合并包、场景和跨 Bundle 重定向，沿序列化数据记录对象、属性和资源引用。共索引 3,021 个资产，解析 2,994 个资产的序列化内容，记录 5,367 条依赖边，其中 6 条在本地索引中未定位目标。主包由 CLI 标记，内建包按 Cocos 标准识别，共用包按发布范围识别。[依赖图](inspector-output/m2-recovery/dependency-graph.json) · [Cocos 3.8.5 Bundle 实现](https://raw.githubusercontent.com/cocos/cocos-engine/v3.8.5/cocos/asset/asset-manager/config.ts) · [编译序列化源码](https://raw.githubusercontent.com/cocos/cocos-engine/v3.8.5/cocos/serialization/deserialize.ts)

| Bundle | 用途 | Import 版本命中 | Native 版本命中 |
| --- | --- | ---: | ---: |
| `game` | 游戏主包 | 17 / 17 | 54 / 127 |
| `main` | 启动场景 | 1 / 1 | 2 / 2 |
| `internal` | 内建资源 | 1 / 1 | 0 / 0 |
| `annin` | 共享框架 | 90 / 90 | 20 / 564 |
| `annin_loading` | 共享加载界面 | 9 / 9 | 3 / 22 |
| **合计** | | **118 / 118** | **79 / 715** |

**场景静态覆盖单独统计。** 以 `db://assets/Game.scene` 为根，沿序列化引用和 Bundle 重定向可到达 12 个资产，12 个 Import 均成功解析，2 个所需 Native 均可定位，闭包内没有悬空 UUID。通过游戏代码按需加载的界面、效果或音频可能使用其余 Bundle 资源。[Bundle 与场景覆盖](inspector-output/m2-recovery/resource-coverage.json)

## 美术与音频

| 恢复项 | 实测 |
| --- | --- |
| 原始图片 | 29 张已关联 Bundle，15 张为未索引的 CDN 图片，共 44 张 |
| 原始音频 | 33 个 MP3 按原字节保存，可回溯至 M1.5 已完整解码的文件 |
| SpriteFrame | 493 个成功，其中 188 个为旋转图集区域。754 个缺少可定位的本地纹理，另有 3 个使用运行时 RenderTexture |
| Spine | 输出 11 组，8 组包含骨骼、图集和纹理，3 组保留骨骼和图集且缺少 `PropCard.png` |

SpriteFrame 分别保存原尺寸透明画布 PNG、裁剪 PNG 和属性 JSON。工具按 Cocos 的旋转规则恢复朝向，支持中心偏移与透明边距，并保留九宫格边距、枢轴和序列化属性。半像素偏移的画布放置使用确定性的舍入，属性文件保留精确偏移。旋转、原尺寸和透明像素已做逐像素测试。Spine 的图集页面按文件名和声明尺寸核对，动画播放尚待验证。[旋转帧样例](inspector-output/m2-recovery/library/sprite-frames/game/res/plist/main/MG_headicon_bg/spriteFrame--5235d2724534.png) · [Spine 骨骼样例](inspector-output/m2-recovery/library/spine/game/res/spine/Bet_Lock--d0c37cbe93d0/skeleton.skel) · [音频样例](inspector-output/m2-recovery/library/game/res/mp3/Light_Close--9007866f08ca.mp3) · [Cocos SpriteFrame 源码](https://raw.githubusercontent.com/cocos/cocos-engine/v3.8.5/cocos/2d/assets/sprite-frame.ts)

## Scene、Prefab 和其他结构

- **Scene 和 Prefab。** 生成 1 份 Scene 和 97 份 Prefab 节点树，保留名称、层级、本地变换、组件属性、对象 ID 和资源 UUID。扁平对象表供回查引用。Prefab 嵌套实例按序列化字段呈现。[启动场景](inspector-output/m2-recovery/structures/scene/main/assets/Game--81b360d74055.json) · [UI Prefab](inspector-output/m2-recovery/structures/prefab/game/res/prefab/main/UI--8f795e7f48b8.json)
- **CCON AnimationClip。** 113 份输出包含解析后的 JSON 对象及引用，记录 105 个二进制块的源偏移、长度和 SHA256。曲线二进制解码及播放尚未验证。[动画样例](inspector-output/m2-recovery/structures/animation/game/res/clip/main/Tools_In--ac23ffed2989.json) · [Cocos CCON 源码](https://raw.githubusercontent.com/cocos/cocos-engine/v3.8.5/cocos/serialization/ccon.ts)
- **Mesh、材质和粒子。** 3 份 Mesh 的编码和量化字段可读，缓冲区上界均通过文件长度检查。提取了 34 份材质属性和 3 份粒子 plist 的配置及引用。网格几何解码和渲染效果尚未验证。[可行性分析](inspector-output/m2-recovery/feasibility.json)

## 自有样本与验收范围

使用原创生成器制作临时测试项目，并用本机安装的 Cocos Creator 3.8.8 构建 Web Mobile。自动化测试读取真实构建的主包、资源包及设置，验证测试节点的位置、缩放、UITransform 和 PNG 的半透明像素。ColorGame 的实际采集验证了 3.8.5。其他测试覆盖批次补齐场景依赖、ZIP 成员重复来源、输出及成员路径检查和 CCON 边界校验。[自有项目生成器](tools/build_cocos_fixture.py) · [Creator 命令行构建文档](https://docs.cocos.com/creator/3.8/manual/en/editor/publish/publish-in-command-line)

自动化测试通过 **32 项**。对 ColorGame 结果独立复算了 240 个源内容哈希与 1,797 个输出文件的哈希，并逐一检查了 188 个旋转 SpriteFrame 的裁剪图与最终画布中的像素一致性。

当前支持 Cocos 3.8 合并 JSON、独立 JSON、独立 CCON 及 ZIP 中的对应文件。其他编译序列化布局会在报告中保留缺口。成果用于资源整理和结构分析，原编辑工程的完整可恢复性与游戏运行等价性仍待验证。
