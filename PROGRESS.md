# GameReverseAI M1 进度

状态为已完成，更新于 2026 年 11 月 26 日。

## 现状盘点

- `page.html` 是通过 curl 保存的原始 HTML，用于离线验收。
- `probe.mjs` 和 npm 清单记录已有 Playwright 探测实验。
- `desktop_probe.py` 和 `evidence/screenshots/` 保留桌面采集脚本与 10 张既有截图。
- M1 Python 工具放在 `web_resource_inspector/`，自有回环测试站点和自动化测试放在 `tests/`。

## 实施计划与完成情况

- [x] 检查项目、记录原实验文件校验值，确定独立 Python CLI 及版本化 JSON 的边界。
- [x] 实现 HTTP 探测、HTML 声明解析、相对 URL 解析及统一资源索引。
- [x] 实现授权下载、每跳白名单、速率与并发控制、文件去重、完整性检查和缓存复用。
- [x] 实现本地目录扫描、格式识别和四份结构化及可读报告。
- [x] 通过现有 HTML、原有截图及自有测试站点验证，记录实际测试数据。
- [x] 补齐安装命令、使用示例、架构说明和 M1 验收报告。

自动化测试通过 24 项。实际资源请求针对本地自有测试站点，参考页使用保存的原件离线解析。M1 实施范围为静态声明索引、授权资源获取与本地文件识别。

## 目标页复测

- [x] 对 `showGame=true` 实测公开 HTML，HTTP 200，内容与原快照一致。
- [x] 在 CLI 和报告中显示索引总数及下载是否启用。
- [x] 增加 HAR 离线索引与白名单正文提取，扩展后 27 项自动化测试通过。
- [x] 用游戏正常运行期间的 Fiddler HAR 和 Raw Files 核对本次采集的美术与运行时资源。

## M1.5 运行时侦察

- [x] 核对 Fiddler HAR 与 Raw，生成 275 条网络记录和 218 个文件的映射及完整性清单。
- [x] 确认 Cocos Creator 3.8.5，分析五个 Bundle 的版本索引、依赖、ZIP 及序列化证据。
- [x] 验证游戏图片和音频，生成 43 张图片的缩略图总览，并恢复 SpriteFrame 与 Spine 样例。

已完成本次采集的覆盖核对。完整素材库的原生文件覆盖率和未验证的恢复环节见 [M1.5 运行时侦察报告](M1_5_RUNTIME_REPORT.md)。

## M2 Cocos 资源恢复

- [x] 本地 HAR、Raw 与 ZIP 多批次导入，内容去重、来源追踪和覆盖率增量。
- [x] 解析 Cocos 3.8 Bundle、版本、压缩 UUID 和跨包依赖，统计启动场景的静态覆盖率。
- [x] 批量恢复原始图片、音频、SpriteFrame 与可配对的 Spine 资源。
- [x] 输出 Scene、Prefab、CCON 动画结构及 Mesh、材质、粒子可行性报告。
- [x] 使用 ColorGame 3.8.5 采集和自有项目的 Creator 3.8.8 Web 发布产物验收。

[M2 验收结果和 CLI 说明](M2_RECOVERY_REPORT.md)

## M3 编辑器工程验证

ColorGame 工程验收尚未完成。下列完成项涵盖 ColorGame 静态分析、资产入库与 RecoveryTest 工具验收。

- [x] 完成 ColorGame 的 UI、Scene、Stage 静态分析及六条跨 Bundle 重定向诊断。
- [x] 在现有 RecoveryTest 创建原创 Creator 3.8.8 基准并发布为 Web Mobile。
- [x] 实现独立 CocosProjectGenerator、UUID 映射、可重复生成及编辑冲突备份。
- [x] 验证原创 Scene 和 Prefab 的编辑器导入与可编辑性、SpriteFrame 绑定、浏览器预览及 Web Mobile 构建。
- [x] 保存截图、依赖、组件和未恢复引用报告。
- [x] 通过 ColorGame 的 Creator MCP 导入 M2 已提取的媒体。594 个原始文件逐字节校验，AVIF 另有一份解码像素一致的 PNG 兼容副本。逐文件记录导入器、UUID 和 SpriteFrame 子资源。[导入报告](inspector-output/m3-colorgame-media/import-report.json)

[M3 验收与 CLI 说明](M3_PROJECT_RECOVERY_REPORT.md)

### M3.6 通用转换器

- [x] 独立管理源引擎和目标编辑器版本，使用自有 3.8.5 Web Mobile 样本验证转换到 3.8.8。
- [x] 两种资源映射格式在两套生成器中产生相同的资产哈希，并报告缺失、无效和歧义映射。
- [x] 验证原创 BitmapFont、字体图集关联和缺失字体降级。
- [x] 在 Creator 回读和 Chrome 预览中验证嵌套 Prefab、节点引用、禁用组件和节点顺序。

| 状态 | 当前范围 |
| --- | --- |
| 已完成 | 独立版本预检、两种映射格式的规范化、BitmapFont 审计，以及两套转换器的自有 3.8.5 → 3.8.8 实测 |
| 部分完成 | 缺失字体降级已验证生成结果，尚无对应浏览器截图。版本默认值按已核对的属性覆盖 |
| 未完成 | 其他版本组合及未核对的属性、覆盖组合 |
| 存在阻塞 | 当前验收无安装阻塞。无法确定源版本或使用未登记版本对时，CLI 会报错并停止转换 |

[M3.6 实测证据和复现命令](M3_PROJECT_RECOVERY_REPORT.md#m36-通用转换器验收)

- [README](README.md)
- [架构设计](ARCHITECTURE.md)
- [实际测试报告](TEST_REPORT.md)
