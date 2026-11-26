# GameReverseAI · WebResourceInspector M1

WebResourceInspector 是独立的 Python CLI。它探测 HTTP 响应，索引 HTML 明确声明的资源，按授权域名获取资源，并扫描已有本地文件。四份报告可作为后续分析模块的输入。

## 安装

需要 Python 3.10 或更新版本。在项目根目录运行以下命令。使用虚拟环境可以将 M1 依赖与原有桌面截图实验的依赖隔离。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

以下示例使用 `python`，可替换为虚拟环境中的 Python 路径。

## 快速使用

离线分析原始网页快照，以及扫描已有截图目录。

```powershell
python -m web_resource_inspector inspect .\page.html --out .\inspector-output\page
python -m web_resource_inspector scan .\evidence\screenshots --out .\inspector-output\screenshots
```

本地 HTML 默认按该文件的位置解析相对引用。已知网页原始地址时，可给本地副本指定 `--base-url`。

```powershell
python -m web_resource_inspector inspect .\page.html --base-url https://example.test/site/index.html --out .\inspector-output\resolved
```

在第一个终端启动自有测试站点。

```powershell
python -m tests.local_site --port 8765
```

在第二个终端执行探测、远程声明分析和授权下载。用同一个 `--out` 重跑下载命令可验证缓存复用。

```powershell
python -m web_resource_inspector probe http://127.0.0.1:8765/go --timeout 3
python -m web_resource_inspector inspect http://127.0.0.1:8765/go --out .\inspector-output\remote
python -m web_resource_inspector inspect http://127.0.0.1:8765/go --download --allow-domain 127.0.0.1 --concurrency 2 --rate 5 --out .\inspector-output\download --verbose
python -m web_resource_inspector inspect http://127.0.0.1:8765/blockers.html --download --allow-domain 127.0.0.1 --timeout 0.10 --rate 20 --out .\inspector-output\blockers
```

`blockers.html` 用于验证失败路径，预期退出码为 1。查看具体命令参数可使用 `python -m web_resource_inspector inspect --help`、`probe --help` 或 `scan --help`。

## 命令与配置

| 命令 | 输入与行为 |
| --- | --- |
| `probe URL` | 用 GET 采集 HTTP 响应头和重定向元数据，向标准输出写 JSON。探测耗时以最终响应头到达或失败为截止点。 |
| `inspect SOURCE` | 输入 HTTP(S) URL 或本地 HTML 文件。默认只获取远程源 HTML，或读取本地文件，然后索引其中的资源声明。 |
| `inspect SOURCE --download` | 获取白名单内的资源。可重复使用 `--allow-domain`，也可通过配置提供名单。所有跳转及远程源页面都受同一名单约束。 |
| `scan DIRECTORY` | 读取普通文件的样本并计算全文件 SHA256。输出目录可以位于扫描目录内，扫描会跳过该输出子目录。 |
| `import-har CAPTURE` | 离线索引 HAR 已记录的 HTTP(S) GET 请求。加 `--extract` 后按授权主机名保存 HAR 内已有的响应正文。 |

白名单以精确主机名为单位，可填写域名、IPv4 或不带方括号的 IPv6。子域名分别授权，同一主机名下的端口共享授权。可以使用 `--refresh` 重新获取；默认对已缓存的资源核对文件大小、SHA256 和当前授权范围。HTTP 401、403、407、429、451、511、已识别的验证响应及静态资源返回的意外 HTML 会阻塞对应任务，并保留原因。

每个子命令均支持 `--config PATH`。自定义 JSON 可以只提供要修改的字段，默认值来自 [settings.json](web_resource_inspector/settings.json)。同名命令行参数覆盖配置。`--allow-domain` 出现时，命令行名单覆盖配置名单。

| 配置项 | 默认值 | 命令行 |
| --- | ---: | --- |
| `timeout` | 15 秒 | 探测和分析使用 `--timeout`，分别限制连接、读、写和连接池等待 |
| `max_redirects` | 5 次 | JSON |
| `max_concurrent` | 3 | 下载使用 `--concurrency` |
| `requests_per_second` | 2 | 下载使用 `--rate`，每次 HTTP 请求和重定向均计入 |
| `max_html_bytes` | 8 MiB | JSON |
| `max_download_bytes` | 100 MiB | JSON |
| `max_har_bytes` | 256 MiB | JSON |
| `allowed_domains` | 空数组 | 下载使用可重复的 `--allow-domain` |

`inspect` 和 `scan` 默认写到 `./inspector-output`。`--verbose` 会输出每个下载任务的状态。退出码 `0` 表示完成，`1` 表示存在 HTTP 或资源任务失败、阻塞，`2` 表示参数、配置或报告写入错误。

## 结果文件

| 文件 | 内容 |
| --- | --- |
| `resource-manifest.json` | 版本化资源索引、源 HTML 证据、资源 URL、声明位置、检测特征、状态、文件哈希及重复关系 |
| `domain-summary.json` | 按主机名汇总的总数、类型和状态 |
| `download-report.json` | 下载任务结果及 HTTP 元数据，未启用下载时 `executed` 为 `false` |
| `analysis-report.md` | 类型、域名、状态统计，成功记录、失败及阻塞原因和未知资源 |

下载内容与源 HTML 证据存入输出目录下的 `blobs/`，成功任务的缓存索引存入 `receipts/`。这两个目录随输出目录一起保留时，报告中的相对路径和缓存都可继续使用。扫描报告记录现有文件的绝对路径。

HTML 分析覆盖标准资源标签、`srcset`、资源相关的 `link`、社交媒体资源元数据及 HTML 内嵌 CSS 的 URL。命令行会显示索引状态及下载是否启用。JS、CSS 和 iframe 触发的请求可以用运行期间取得的 HAR 补充索引。

## 索引和提取运行时资源

如果已有游戏在正常运行期间导出的 HAR，先索引其中的已记录请求，查看域名与资源类型分布。

```powershell
python -m web_resource_inspector import-har .\game.har --out .\inspector-output\game-index
```

如果 HAR 包含响应正文，可以从文件中提取获授权的素材。将示例域名换为 `domain-summary.json` 中已获授权的主机名。多个域名每个都填一次 `--allow-domain`。

```powershell
python -m web_resource_inspector import-har .\game.har --extract --allow-domain assets.example.test --out .\inspector-output\game-assets
```

`captured` 表示已经保存了 HAR 内的正文。`unavailable` 表示缺失正文、只有部分响应或缺少二进制编码。`blocked` 表示主机未授权或记录显示访问受限。相关行可在 `resource-manifest.json` 中按 `resource_type` 筛选，`features.original_filename` 是 URL 中的原文件名，`local_path` 指向输出目录下的内容文件。

HAR 导入全程离线。Base64 二进制按原字节保存，HAR 中提供的文本按 UTF-8 保存。覆盖范围取决于采集期间实际发生的请求及导出文件保留的正文。按需加载的关卡或画面需要出现在采集范围内，游戏资源包作为收到的文件保存。工具既不重放 HAR 请求，也不导出原始 HAR 或复制其请求头到报告中。

## 测试与文档

```powershell
python -m pytest -q
```

受限 Windows 环境若无法访问系统临时目录，可给 pytest 指定项目中的专用临时目录。

```powershell
python -m pytest -q --basetemp .m1-pytest-run
```

- [架构设计](ARCHITECTURE.md)
- [M1 实际测试报告](TEST_REPORT.md)
- [实施进度](PROGRESS.md)
