# WebResourceInspector M1 架构

## 请求与数据流

```text
CLI + JSON settings
  ├─ probe ───── HTTPClient ─────────────────────── HTTPResult → stdout JSON
  ├─ inspect ── Local HTML or HTTPClient ── HTML analyzer ─────┐
  │                            └─ Source document → BlobStore │
  │                  Downloads ── HTTPClient ──── BlobStore ──┤
  └─ scan ───── Directory scan + file identification ────────┤
                                                              ↓
                                                       ResourceManifest
                                                              ↓
                                                         Four reports
```

| 模块 | 职责 |
| --- | --- |
| `config.py` / `settings.json` | 加载默认值、JSON 覆盖和显式 CLI 参数，规范化和验证授权主机名 |
| `http.py` | 发起 HTTP 请求、执行每跳校验与节流，记录状态、响应头、重定向链、耗时和请求错误；通过回调交付响应 |
| `html.py` | 用 BeautifulSoup 遍历 HTML 声明，用 tinycss2 读取内嵌 CSS，解析相对路径并保留原始引用及出处 |
| `har.py` | 从本地记录索引运行时 GET 请求，按主机授权提取已记录的完整响应，并复用内容存储 |
| `manifest.py` | 提供 `ResourceManifest`、`Resource` 和 `Reference`，对同一 URL 的多处声明建立关联 |
| `download.py` | 根据索引调度任务，限制并发，核对缓存和授权状态，识别获取结果 |
| `storage.py` | 流式计算 SHA256 和大小，维护内容寻址文件和 URL 缓存记录，原子替换单个输出文件 |
| `identify.py` / `scan.py` | 在固定大小样本上识别常见格式，扫描本地普通文件并记录全文件指纹 |
| `reports.py` | 从统一索引生成汇总 JSON、任务 JSON 和 Markdown |

分析器的输入是源证据与来源标识，输出是 `ResourceManifest` 的资源及关系。未来的读取方可通过版本化 JSON 消费报告，新增分析器可沿用资源与关系模型、HTTP 客户端和存储接口。

## 索引格式 v1

- 顶层含 `schema_version`、生成时间、操作、来源、输出根目录、源文档证据、问题和资源列表。源 HTML 在 `documents` 中记录，资源统计以 `resources` 为单位。
- 网页资源 ID 为去片段后的解析 URL 的 SHA256。扫描资源 ID 为本地文件绝对 URI 的 SHA256。资源 ID 用于关联条目，`sha256` 用于标识资源内容。
- `references` 保留来源、声明关系、原值、可用的源码行号及声明类型。相同 URL 的重复声明合并到一个条目，原始引用关系仍保留。
- 一个条目保有 URL、类型、域名、路径、字节数、SHA256、获取状态、异常原因及检测特征。成功条目可以记录 HTTP 元数据，探测受阻的跳转也保留实际收到的响应。
- 存入 `blobs/` 的条目使用相对于输出根目录的 POSIX 风格路径，例如 `blobs/a1/a1…`。本地扫描及本地文件引用使用绝对路径。缺少的值使用 `null`。
- 获取状态包括 `discovered`、`downloaded`、`cached`、`scanned`、`blocked`、`failed`、`skipped`。`duplicate_of` 指向本次清单中首个拥有相同内容 SHA256 的条目。

## 调度、授权与证据

下载管理器每次运行使用有限的线程池，HTTP 客户端共享全局请求节流器。请求在发出前检查白名单，所有重定向逐跳检查。下载运行也对源文档请求执行这一策略。主机名比较经过大小写和 IDNA 规范化，授权粒度为主机名。出现访问拒绝、限流、已识别的验证挑战或静态资源响应为 HTML 时，记录状态并结束对应任务。对返回成功状态的验证页使用响应头及最多 32 KiB 前缀识别常见特征，检测结果取决于服务端响应包含的证据。

响应体流式写入暂存文件，按解码后字节数执行上限，计算全文件 SHA256，并校验未使用内容编码时的 `Content-Length`。压缩传输采用 HTTPX 的解码和协议层长度检查，保存的是解码后的内容字节。成功后才发布内容文件，失败会清理该任务的暂存文件。相同内容共享同一个文件，首次请求不同 URL 时可各自发生。文件头检查用于格式分类，完整性校验用于发现截断、存储损坏及不完整写入。

缓存按资源 ID 记录成功响应及内容哈希。复用前重新核算本地文件大小与 SHA256，并按当前配置验证原始 URL、重定向各跳及最终 URL。`--refresh` 触发重新获取。新请求失败时使旧缓存记录失效，已保存的内容证据继续可用。每次分析都读取源页面以更新声明列表。JSON 缓存和独立报告各自原子写入。同一输出目录应由一次 CLI 运行生成一组报告，独立并行运行可各用一个输出目录。

本地识别综合文件签名、扩展名和文本特征。样本最大为 64 KiB，大文件仍计算全文件指纹。未知二进制只记录样本字节数、扩展名、推测 MIME 和最多 32 字节的文件头。对于归档或可执行脚本，识别只读取字节。目录扫描跳过符号链接和 Windows 重解析点。

HAR 导入以 `har.response` 关系标记原条目的数组位置。同一 URL 有多次观察时，保留成功提取的响应和各次条目引用。新增状态包括 `captured`、`unavailable` 和 `redirected`。源文档记录 HAR 的 SHA256 和条目计数，纯文本与 Base64 响应用 `capture_representation` 区分。HTML 静态分析与 HAR 运行时记录可各自用于覆盖范围核对。
