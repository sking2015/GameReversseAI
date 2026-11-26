# WebResourceInspector M1 实际测试报告

验收日期为 2026 年 11 月 26 日。运行环境为 Windows、Python 3.10.11、HTTPX 0.28.1、BeautifulSoup 4.14.3、tinycss2 1.4.0 和 pytest 8.4.2。

## 自动化测试

```powershell
python -m pytest -q --tb=short --basetemp .m1-pytest-final
```

实测 **24 项通过，耗时 4.97 秒**。`python -m pip check` 返回 `No broken requirements found.`。测试使用工作区中的 pytest 专用临时目录，以避开当前 Windows 环境的系统临时目录访问限制。

| 验收场景 | 实测结果 |
| --- | --- |
| HTTP 响应 | 捕获 200、重复响应头字段、Content-Type、Content-Length 和耗时 |
| 相对引用 | 验证文档重定向后的来源路径、HTML `base`、`srcset`、片段移除、内嵌 CSS、离线文件路径和多处声明关系 |
| 重定向 | 验证 302 与 307、重定向次数上限，以及解析缓存时重新校验授权 |
| 格式识别 | 验证图片、音频、视频、字体、JSON、文本、JavaScript、归档和未知二进制 |
| 去重与完整性 | 验证相同内容共享文件、gzip 解码、全文件 SHA256、文件损坏后重取以及截断响应清理 |
| HTTP 超时与错误 | 验证请求超时、403、404、200 验证页、挑战响应头及伪装为静态资源的 HTML |
| 白名单及限速 | 验证缺失名单拒绝运行、初始资源与跳转目标检查、缓存授权复核、最大并发及请求间隔 |
| 报告 | 验证四份报告生成、下载状态、阻塞原因、未知文件与原始 HTML 字节证据 |

## CLI 实测

HTTP 测试由 `tests.local_site` 的回环服务器提供资源。参考页验证使用现有 `page.html) 本地文件。

| 场景 | 实测结果 |
| --- | --- |
| 探测自有站点 `/go` | 302 → 200，最终 Content-Type 为 `text/html; charset=utf-8`，Content-Length 为 359 |
| 参考页离线分析 | 4 个资源，包含 2 张图片、1 个 JavaScript 文件、1 个 CSS 文件，均来自同一个资源主机 |
| 首次授权下载 | 7 项下载成功，其中 2 项为重复内容，共 5 份不同的资源内容文件 |
| 重复授权下载 | 7 项从缓存读取，新增静态资源请求为 0 |
| 阻塞与失败 | 5 项阻塞、3 项失败。白名单外目标命中 0 次，失败任务均没有发布内容文件 |
| 扫描截图目录 | 10 个文件全部识别为图片 |

以下为运行时生成的报告，回环 URL 保留当次使用的动态端口。

- [参考页资源清单](verification/page-html/resource-manifest.json)
- [本地下载与缓存结果](verification/local-download/download-report.json)
- [本地阻塞与失败结果](verification/local-blockers/analysis-report.md)
- [原有截图扫描结果](verification/screenshot-scan/analysis-report.md)

原始 `page.html`、`probe.mjs`、`desktop_probe.py`、`package.json` 和 `package-lock.json` 的 SHA256 与实施前一致。截图目录经扫描后仍保留原始 10 个文件。

## 目标 URL 复测与运行时补充

- `https://jiligames.com/PlusIntro/197?showGame=true` 的 HTML 请求返回 HTTP 200、3,387 字节，SHA256 与原 `page.html` 一致。静态报告列出 4 项公开声明，其中 2 项图片、1 项 JavaScript 和 1 项 CSS。该响应体中没有直接声明游戏 iframe，现有证据无法确认游戏引擎及运行时资源总量。
- 扩展后的测试套件共 **27 项通过，耗时 5.38 秒**。新增覆盖 HAR 离线索引、二进制提取、重复 URL、重复内容、未知扩展名、损坏正文、缺失正文及授权范围。
- 使用本地 HTTP 测试站点的真实 PNG 响应生成一份 HAR，通过独立 CLI 进程提取了 68 字节的 PNG。提取文件的实际字节和 SHA256 与本地服务器响应一致。
