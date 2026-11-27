# M3 Cocos 编辑器工程转换验证

在现有 `projects/RecoveryTest` 中完成了从原创 Creator 3.8.8 发布产物到编辑器 Scene、Prefab 和资源的往返验证。生成的 Scene 和两个 Prefab 已导入 Creator。Web Mobile 构建与浏览器预览通过。ColorGame 的交付为三个主 Prefab 的结构和依赖报告。

## 交付复核

**M3 的 ColorGame 场景验收未完成。** 已将 M2 媒体导入 `projects/ColorGame/assets/M2RecoveredMedia`。现有场景截图、运行截图和节点绑定结果都来自 RecoveryTest。ColorGame 的 Prefab 统计来自静态分析。

ColorGame 导入时校验了 594 个原始文件的 SHA256。Creator 识别出 493 个 SpriteFrame 子资源、33 个音频和 8 套完整 Spine。3 套 Spine 缺少 `PropCard.png`。一个 AVIF 保留原文件，并另存了像素一致且通过 Creator 导入的 PNG。[媒体导入报告](inspector-output/m3-colorgame-media/import-report.json)

| 验收问题 | 结果与证据 |
| --- | --- |
| Reference.scene 是否完成 Web Mobile 构建 | 是。Creator 日志记录了完成标记，且产物包含启动页和打包后的场景。[构建日志](inspector-output/m3-baseline-build/creator-with-prefabs.log) · [打包场景](inspector-output/m3-baseline-build/build/web-mobile/assets/main/import/46/46b4768a-bcd7-4fc5-abad-c3784dd1221d.2867e.json) |
| M2 是否从发布产物重新提取 | 是。复算发布场景与两个 Prefab 的输入 SHA256，均与 M2 清单一致。[M2 提取清单](inspector-output/m3-reference-recovery/asset-manifest.json) · [提取的节点结构](inspector-output/m3-reference-recovery/structures/scene/main/assets/M3Baseline/Reference--f19b9820a2de.json) |
| 是否有独立生成器 | 是。生成命令读取 M2 JSON 和内容文件，入口为 `python -m cocos_project_generator`。[CLI 源码](cocos_project_generator/__main__.py) |
| 是否生成了独立场景 | 是。生成的 Scene 和两个 Prefab 使用新的 UUID。[生成的 Scene](projects/RecoveryTest/assets/M3Generated/Structures/Reference-b6181492.scene) · [生成的面板 Prefab](projects/RecoveryTest/assets/M3Generated/Structures/ReferencePanel-5a318d39.prefab) · [映射](inspector-output/m3-generated/uuid-mapping.json) |
| 是否通过实际编辑器和预览验证 | 是。编辑器打开了生成的 Scene 和面板 Prefab，Label 实际修改后恢复。复跑浏览器验证，场景 9 节点、面板 Prefab 6 节点，两者的 SpriteFrame UUID 一致，页面异常为 0。[编辑记录](inspector-output/m3-evidence/editor-edit-verification.json) · [复跑结果](inspector-output/m3-recheck/preview-verification.json) |
| 是否全部由发布数据生成 | 是，指恢复场景和两个 Prefab 的生成输入。重新从 M2 产物在内存生成后，UUID 映射与存档一致。与当前工程文件逐对象比较，差异为导入后的文件名式 `_name` 及两份 Prefab 根资产补全的 `persistent: false`。原始编辑器 Scene 和 Prefab 文件只作为原创发布构建的上游输入。 |

## ColorGame 主 Prefab 分析

| Prefab | 节点 | 层级深度 | 内建组件 | 自定义组件 | 直接依赖 | 传递依赖 | 缺 Native | 引用未定位 | Prefab 依赖 | 内嵌实例 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| UI | 375 | 9 | 706 | 50 | 91 | 136 | 0 | 0 | 2 | 1 |
| Scene | 58 | 7 | 22 | 12 | 15 | 27 | 0 | 0 | 0 | 0 |
| Stage | 13 | 4 | 5 | 7 | 26 | 188 | 0 | 0 | 8 | 3 |

根节点深度按 1 计。节点数来自各 Prefab 自身的可读树，依赖数来自 M2 索引的可达闭包。缺 Native 为 0 的范围仅限三个 Prefab 已静态解析的闭包。全 Bundle 中仍只有 79 / 715 个 Native 版本已定位。逐组件数量，以及 AnimationClip、Spine、Mesh 和材质的依赖明细见 [主 Prefab 分析](inspector-output/m3-analysis/main-prefab-analysis.md) 和 [机器可读覆盖率](inspector-output/m3-analysis/main-prefab-coverage.json)。

六条未定位边均为 `game → main` 的 Bundle 重定向，分别涉及 `Loading_Right`、`Loading_left`、`logo_en` 的 ImageAsset 与 Texture2D。目标 `main` 已采集，但没有这六个确切 UUID。它存在三个同根 UUID 的 SpriteFrame 子资源，子资源类型与所求目标不同。报告保留了每条边、预期类型、对应候选和源导入位置。

补充核对了直接 Sprite 组件的引用。`UI` 有 131 个对应已导出的静态图、1 个指向运行时 RenderTexture、28 个未序列化 SpriteFrame。`Scene` 各有 1 个静态图和运行时 RenderTexture。`Stage` 自身没有 Sprite 组件，传递依赖中有 102 个已导出的静态 SpriteFrame 和 2 个运行时 RenderTexture。M2 现将 `CloseUp`、`ChestDice`、`AppBlurBG` 三个运行时渲染目标单独列出。这些数据用于定位素材和组件，无法替代 Creator 的实际绑定测试。[缺失及运行时渲染目标](inspector-output/m2-recovery/missing-assets.json)

## 原创编辑器样本和转换

在 `RecoveryTest/assets/M3Baseline` 使用 Creator 创建了基准 Scene 和两个 Prefab。样本包含多层节点、Canvas、Camera、Sprite、Label、UITransform、Widget、Layout、Button、Mask、UIOpacity 和原创 `RecoveryProbe` 组件。SpriteFrame 来自原创透明 PNG。将两个 Prefab 放入仅用于构建验证的资源目录后，发布产物提供独立的 Prefab 数据；发布版 Scene 中的节点已展开。转换器保留输入中仍存在的 Prefab 实例结构，并通过回归测试核对嵌套引用重映射。源发布数据不含实例身份时，输出保留普通节点树。

转换器只读取 M2 输出接口，重新分配项目内 UUID，生成 Creator 对象表和元数据。引用从 M2 依赖图追踪跨 Bundle 重定向，SpriteFrame 与 Texture2D 按编辑器导入器的实际子资源记录绑定。恢复图片按内容和 SpriteFrame 属性去重。缺少 SpriteFrame 时使用原创双色占位图，并对每条缺失引用写明原 UUID 和替代 UUID。原始业务组件只保留覆盖记录中的类型和属性。按钮事件及不能转换的引用也有明细。

## 编辑器与运行验证

- 生成一份 9 节点的 Scene、一份 6 节点的面板 Prefab 和一份 1 节点的图标 Prefab。浏览器中的节点数与对应的结构化输入一致。
- Creator 已打开生成的 Scene 与面板 Prefab。用 Creator 将生成 Prefab 的 Label 文本改为测试字符串，读取确认后恢复原值。
- Web Mobile 构建通过。浏览器实测场景和独立加载实例化的面板 Prefab 绑定同一个新 SpriteFrame，Label 文本正确，未记录 JavaScript 页面异常。
- 用自有 WAV、手工构造的 TrueType 字体和原创 Spine JSON、图集与贴图验证三个导入器。Creator 接受了新 UUID，三项均为 `imported=true`。本次验证范围为导入，Spine 动画播放和多页图集仍待验证。
- ColorGame 的结构证据来自 3.8.5，往返和导入验收基准来自 3.8.8。3.8.5 发布包特有组件及属性在 3.8.8 的编辑运行兼容性仍待验证。
- 34 项自动化测试通过，覆盖嵌套 Prefab 引用、跨包 SpriteFrame、编辑冲突保护和备份后重新生成。

证据包括 [Editor 场景截图](inspector-output/m3-evidence/editor-scene.webp)、[Editor Prefab 截图](inspector-output/m3-evidence/editor-prefab.webp)、[浏览器预览](inspector-output/m3-evidence/preview.png)、[浏览器断言](inspector-output/m3-evidence/preview-verification.json)、[编辑器修改测试](inspector-output/m3-evidence/editor-edit-verification.json)、[媒体导入验证](inspector-output/m3-evidence/media-import-verification.json) 和 [Web Mobile 构建日志](inspector-output/m3-generated-build/creator-prefab.log)。

## CLI

分析三个主 Prefab。

```powershell
python -m cocos_project_generator analyze --source .\inspector-output\m2-recovery --prefab res/prefab/main/UI --prefab res/prefab/main/Scene --prefab res/prefab/main/Stage --out .\inspector-output\m3-analysis
```

用原创基准发布产物做往返恢复。

```powershell
python -m cocos_asset_recovery --raw 'original=inspector-output/m3-baseline-build/build/web-mobile' --out .\inspector-output\m3-reference-recovery
python -m cocos_project_generator generate --source .\inspector-output\m3-reference-recovery --project .\projects\RecoveryTest --asset 'db://assets/M3Baseline/Reference.scene' --asset ReferencePanel --asset GeometryIcon --out .\inspector-output\m3-generated
python -m pytest -q --basetemp .m1-pytest-m3-run
```

生成只管理选定工程的 `assets/M3Generated`，可用 `--namespace` 更换输出目录。`--asset` 也可选择支持的单个媒体资产。Creator 保存过受管理文件后，默认生成会提示冲突。显式加 `--replace-generated` 会在项目的 `.cocos-project-generator/backups` 中保留原字节，再替换已跟踪文件。未纳入生成器管理的文件受保护。

验证浏览器输出时，复制现有项目文件和生成资产至隔离的构建快照。测试将两个生成的 Prefab 放入快照的 `assets/resources`，以便运行时单独加载。`m3_preview.cjs` 用 Chrome 在回环地址运行发布页，并验证节点数、Label 和贴图绑定。[Creator CLI 构建文档](https://docs.cocos.com/creator/3.8/manual/en/editor/publish/publish-in-command-line)

```powershell
node tools/m3_preview.cjs .\inspector-output\m3-generated-build\build\web-mobile .\inspector-output\m3-evidence ReferencePanel-5a318d39
```

主要结果文件为 [UUID 映射](inspector-output/m3-generated/uuid-mapping.json)、[组件覆盖](inspector-output/m3-generated/component-coverage.json) 和 [未恢复的引用](inspector-output/m3-generated/unresolved-references.json)。

## M3.6 通用转换器验收

用官方 Creator 3.8.5 构建原创 Pixel Lab 项目，再由 CocosAssetRecovery 从发布目录生成 M2 结构。发布清单记录的引擎版本为 3.8.5，目标 RecoveryTest 编辑器为 3.8.8。样本包括原创 3 字形 BMFont、一个嵌套 Prefab、禁用的 UIOpacity、Button 指向同一层级下的图标节点，以及一个用于验证未知属性报告的原创组件。 [3.8.5 官方发布页](https://www.cocos.com/en/creator-download) · [源构建日志](inspector-output/m36/source-project/creator-current.log) · [源版本证据](inspector-output/m36/recovery/asset-manifest.json)

| 验收项 | 结果 |
| --- | --- |
| 版本和默认值 | 支持 3.8.5 → 3.8.8 和 3.8.8 → 3.8.8。配置覆盖已核对的变换、锚点等默认值。缺少跨版本验证的字段随报告列出，配置之外的省略字段由目标构造器初始化 |
| 资源映射 | 两种格式分别运行两套生成器，生成 Scene 和 Prefab 的 SHA256 各自一致。绑定时校验资产文件、导入类型、主 UUID、子 UUID 和字体图集元数据 |
| 位图字体 | Creator 和 Chrome 都确认 Label 使用 `cc.BitmapFont`，字形为 A、B、L，图集原尺寸为 64 × 32。单元测试验证图集元数据失配时保留文本并切换系统字体 |
| 嵌套和引用 | Creator 和 Chrome 确认面板的 5 个直接子节点顺序一致，嵌套实例仍引用新的 Prefab UUID，位置覆盖保留为 `[145, 30, 0]`。Button 目标保持指向同一个图标节点，UIOpacity 保持禁用，Label 锚点为 `[0.5, 0.5]` |
| 未知组件 | 跳过原创自定义组件，通过报告保留原始属性 |

- **NodeTreeBuilder** [Scene](projects/RecoveryTest/assets/M36NodeTree/Reference.scene) · [Prefab](projects/RecoveryTest/assets/M36NodeTree/ReferencePanel.prefab) · [嵌套 Prefab](projects/RecoveryTest/assets/M36NodeTree/NestedBadge.prefab) · [编辑器回读](inspector-output/m36/editor-verification.json) · [Chrome 回读](inspector-output/m36/preview-verification.json) · [截图](inspector-output/m36/preview.png)
- **CocosProjectGenerator** [UUID 与输出路径](inspector-output/m36/project-generator-final/uuid-mapping.json) · [编辑器回读](inspector-output/m36/editor-project-generator-final.json) · [Chrome 回读](inspector-output/m36/project-web/preview-verification.json) · [截图](inspector-output/m36/project-web/preview.png)
- **共同证据** [两种映射的 SHA256 比对](inspector-output/m36/mapping-equivalence.json) · [Prefab 默认值与兼容告警](inspector-output/m36/prefab-files.json)

在已打开的 Scene 和 Prefab 编辑页中分别完成了回读。补充独立 CLI 后，再次通过实际 Creator 3.8.8 的 AssetManager 初始化 Scene、实例化 Prefab，两套结果均为 0 项差异。仓库自动化测试共 42 项通过。 [NodeTreeBuilder 回读](inspector-output/m36/editor-cli-recheck.json) · [CocosProjectGenerator 回读](inspector-output/m36/editor-project-cli-recheck.json)

### 分项状态

| 状态 | 验收边界 |
| --- | --- |
| 已完成 | P0 版本预检和两种资源映射格式验收。原创 3.8.5 发布版已实际转换到 3.8.8。BitmapFont 正常绑定、嵌套 Prefab、节点引用和启用状态均已通过实际编辑器和浏览器验证 |
| 部分完成 | 缺失字体已验证生成文件中的系统字体降级和诊断记录，浏览器验收覆盖的是正常字体路径。跨版本默认值仅覆盖版本配置中记录的属性 |
| 未完成 | 其他版本组合、任意未列入配置的字段和更多嵌套覆盖组合的兼容性验证 |
| 存在阻塞 | 本轮实测版本无安装阻塞。若输入版本无法确定或版本对未登记，版本预检和 M2 转换会明确报错，等待配置或实际验证 |

复现时使用本机实际的 Creator 3.8.5 和 3.8.8 可执行文件路径。若保留了 `inspector-output/m36/creator-385/creator.zip`，可从这份 ZIP 恢复 3.8.5。RecoveryTest 与 ColorGame 使用的本地 MCP 扩展需在各自工程安装。 [源发布构建日志](inspector-output/m36/source-project/creator-current.log) · [Creator MCP 扩展](https://github.com/harady/cocos-creator-mcp)

### 独立入口与输入输出

下列入口可分别运行。程序支持 `--help`，子命令的参数可通过 `<子命令> --help` 查看。

| 入口 | 参数与产物 |
| --- | --- |
| `python -m cocos_project_generator.compatibility` | `--input <M2结构JSON>` 与 `--manifest <asset-manifest.json>` 二选一，也可仅传 `--source-engine <版本>`。后者也可为独立结构或多版本清单指定来源。目标通过 `--project <工程>` 或 `--target-editor <版本>` 指定。可选 `--out <JSON>`，省略时输出到标准输出。版本对不支持时返回 2 |
| `python -m cocos_project_generator.resource_mapping normalize` | 必填 `--mapping <JSON> --project <工程> --out <规范映射JSON> --report <诊断JSON>`。可选 `--resource-root <assets子目录>`，默认 `.`。可选 `--input <M2结构JSON>` 以额外检查该结构的资源引用。返回 0 表示全部通过，1 表示已写出有效子集且有问题，2 表示输入或配置错误 |
| `python -m cocos_project_generator.resource_mapping bitmap-font` | 必填 `--project <工程> --asset <相对路径.fnt> --out <JSON>`，可选 `--resource-root`。输出字体 UUID、图集、纹理 UUID 和字形编码 |
| `python -m cocos_project_generator.node_tree_builder` | 必填 `--project --input --resources --report`。可选 `--directory`，默认 `NodeTreeGenerated`。可选 `--format auto|scene|prefab|both`，默认 `auto`，M2 结构按源资产类型生成单个文件，`both` 适用于旧的自定义节点树。其余可选参数为 `--resource-root . --engine-version <源版本> --replace-generated`。输出位于 `<工程>/assets/<directory>`，JSON 报告路径由 `--report` 指定 |
| `python -m cocos_project_generator generate` | 必填 `--source <M2输出目录> --project <工程> --asset <选择器> --out <报告目录>`。可重复传入 `--asset`，支持资产 ID、逻辑路径或场景 URL。可选 `--namespace M3Generated --resources <导入映射JSON> --resource-root . --engine-version <源版本> --replace-generated`。写入 `<工程>/assets/<namespace>`，报告目录包含 `uuid-mapping.json`、`component-coverage.json`、`unresolved-references.json` |
| `python -m cocos_project_generator analyze` | 必填 `--source <M2输出目录> --prefab <选择器> --out <报告目录>`。可重复传入 `--prefab`，输出覆盖率 JSON 和 Markdown |
| `python -m tools.m36_editor_verify` | 传 `--scene <生成报告> --prefab <生成报告>` 或 `--mapping <工程生成器映射>`。必填 `--out <JSON>`，可选 `--namespace <目录>`、`--port 3001` 和 `--open`。使用本机已打开的 RecoveryTest；这是 Pixel Lab 专用验收入口 |
| `node tools/m36_preview.cjs` | 依次传 `<Web Mobile构建目录> <证据目录> <resources中的Prefab路径> <字体UUID> <嵌套Prefab UUID>`。输出 `preview.png` 和 `preview-verification.json` |

M2 输入直接使用 CocosAssetRecovery 写出的 `structures/**/*.json`。顶层包含 `asset`、`source`、`objects`、`references` 和 `tree`，其中 `tree` 包含节点属性、组件、子节点和默认变换标记。资源映射的 `path` 相对于 `<工程>/assets/<resource-root>`，使用斜杠分隔。两个等价的输入示例见 [assets 字典](inspector-output/m36/maps/assets-map.json) 和 [files 数组](inspector-output/m36/maps/files-map.json)。`assets` 以 M2 资产 ID 为键，记录 `original_uuid`、`path` 及 `reference_uuid`，可提供主资产 `uuid` 和 `subassets`。`files` 的每行使用 `asset`、`path`、`editor_uuid` 及 `subassets`，原始 UUID 可从资产 ID 的末段取得。对 SpriteFrame，`reference_uuid` 指向带有 `@f9941` 的子资产。

```powershell
$root = 'inspector-output/m36'
$project = 'projects/RecoveryTest'
$model = (Get-ChildItem "$root/recovery/structures" -Recurse -Filter 'ReferencePanel--*.json').FullName
python -m cocos_project_generator.compatibility --input $model --project $project --out "$root/compatibility-cli.json"
python -m cocos_project_generator.resource_mapping normalize --mapping "$root/maps/files-map.json" --input $model --project $project --out "$root/maps/normalized-files.json" --report "$root/mapping-cli-files.json"
python -m cocos_project_generator.resource_mapping bitmap-font --project $project --asset M36Imported/PixelLab.fnt --out "$root/bitmap-font-cli.json"
```

[版本报告](inspector-output/m36/compatibility-cli.json) · [映射诊断](inspector-output/m36/mapping-cli-files.json) · [字体审计](inspector-output/m36/bitmap-font-cli.json)

### 复现命令

在工作区根目录执行。第一段准备原创 3.8.5 工程，并用实际编辑器构建和解析发布产物。

```powershell
$root = 'inspector-output/m36'
$project = 'projects/RecoveryTest'
$creator385 = 'C:/Path/To/Creator-3.8.5/CocosCreator.exe'
python -m tools.m36_fixture source "$root/source-project"
$source = (Resolve-Path "$root/source-project").Path
Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
Start-Process $creator385 -ArgumentList '--disable-gpu','--project',$source,'--build','platform=web-mobile' -WindowStyle Hidden -Wait
python -m cocos_asset_recovery --raw "original=$root/source-project/build/web-mobile" --out "$root/recovery"
python -m tools.m36_fixture target-media $project
```

用 Creator 3.8.8 打开 RecoveryTest，待 `assets/M36Imported` 导入完成。先生成并导入嵌套的 `NestedBadge.prefab`，再刷新映射并转换两个根资产。

```powershell
python -m tools.m36_fixture maps $project --recovery "$root/recovery" --output "$root/maps"
$badge = Get-ChildItem "$root/recovery/structures" -Recurse -Filter 'NestedBadge--*.json'
python -m cocos_project_generator.node_tree_builder --project $project --input $badge.FullName --resources "$root/maps/assets-map.json" --directory M36NodeTree --report "$root/badge.json"
# 在 Creator 中确认 NestedBadge.prefab 导入完成后继续
python -m tools.m36_fixture maps $project --recovery "$root/recovery" --output "$root/maps" --badge M36NodeTree/NestedBadge.prefab
foreach ($doc in Get-ChildItem "$root/recovery/structures" -Recurse -Filter 'Reference*.json') {
    $kind = if ($doc.BaseName -like 'ReferencePanel*') { 'prefab' } else { 'scene' }
    foreach ($format in 'assets','files') {
        python -m cocos_project_generator.node_tree_builder --project $project --input $doc.FullName --resources "$root/maps/$format-map.json" --directory M36NodeTree --report "$root/$kind-$format.json"
    }
}
python -m cocos_project_generator generate --source "$root/recovery" --project $project --namespace M36ProjectFinal --asset 'db://assets/Reference.scene' --asset ReferencePanel --resources "$root/maps/files-map.json" --out "$root/project-generator-final"
python -m tools.m36_editor_verify --scene "$root/scene-files.json" --prefab "$root/prefab-files.json" --out "$root/editor-verification.json"
python -m tools.m36_editor_verify --namespace M36ProjectFinal --mapping "$root/project-generator-final/uuid-mapping.json" --out "$root/editor-project-generator-final.json"
python -m pytest -q --basetemp .m1-pytest-m36-final
```

回读脚本使用 RecoveryTest 的本地 MCP 端口 3001，默认通过 AssetManager 核对已导入的资产。需要切换标签时，可在保存当前编辑后加 `--open`。浏览器验证使用隔离项目，让 Scene 留在主包，Prefab 放入 `resources` 以便独立加载。把 `$creator388` 设为本机 Creator 3.8.8 可执行文件路径后，运行以下命令。工程生成器可使用同样的流程，将 `--namespace` 改为 `M36ProjectFinal`，并用映射文件中去掉 `.prefab` 后缀的面板路径和嵌套 Prefab 的新 UUID 替换最后一条命令的参数。

```powershell
python -m tools.m36_fixture stage $project --output "$root/target-web-project"
$staged = (Resolve-Path "$root/target-web-project").Path
Start-Process $creator388 -ArgumentList '--disable-gpu','--project',$staged,'--build','platform=web-mobile' -WindowStyle Hidden -Wait
$font = python -c "from tools.m36_fixture import identifier; print(identifier('target/font'))"
$uid = (Get-Content "$root/badge.json" -Raw | ConvertFrom-Json).outputs.prefab.uuid
node tools/m36_preview.cjs "$staged/build/web-mobile" $root ReferencePanel $font $uid
```
