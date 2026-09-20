<p align="center">
  <a href="https://www.adscrawl.net/zh/?utm_source=github&utm_medium=sdk&utm_campaign=adscrawl-python">
    <img src="https://raw.githubusercontent.com/AdsCrawl/adscrawl-python/main/assets/adscrawl-logo.svg" alt="AdsCrawl" width="360" />
  </a>
</p>

<p align="center"><strong>真实浏览器 · 结构化提取 · 截图与自动化</strong></p>

<h1 align="center">Python SDK</h1>

[官网](https://www.adscrawl.net/zh/?utm_source=github&utm_medium=sdk&utm_campaign=adscrawl-python) · [API 文档](https://www.adscrawl.net/docs/) · [获取 API key](https://app.adscrawl.net/register/?utm_source=pypi&utm_medium=sdk&utm_campaign=adscrawl-python) · [English](./README.md)

支持 Python 3.9+，提供同步与异步客户端，零运行时依赖。请求参数沿用 API 和 TypeScript SDK 的 camelCase 字段，便于跨语言复制配置。

## 安装与快速开始

```bash
pip install adscrawl
```

设置服务端环境变量 `ADSCRAWL_API_KEY` 后运行：

```python
from adscrawl import AdsCrawl

client = AdsCrawl()
markdown = client.markdown({
    "url": "https://www.adscrawl.net",
    "waitUntil": "domcontentloaded",
})
print(markdown)
```

也可以使用 `AdsCrawl(api_key="...")`。不要在客户端代码或日志中暴露 API key。

## 网页内容与截图

```python
from pathlib import Path
from adscrawl import AdsCrawl

client = AdsCrawl()
html = client.html({"url": "https://www.adscrawl.net"})
article = client.article({"url": "https://www.adscrawl.net"})
print(article["title"], article["textContent"])

png = client.screenshot({
    "url": "https://www.adscrawl.net",
    "viewport": {"width": 1440, "height": 900},
    "fullPage": True,
})
Path("page.png").write_bytes(png)
```

`html()` 默认返回 HTML；`markdown()` 返回 Markdown；`article()` 返回结构化文章；`screenshot()` 返回 PNG bytes。支持 `selector`、语言、时区、Cookie、指纹、User-Agent、托管 `countryCode` 或自定义 `proxy`。

## Proxy 与指纹演示

完整的 BrowserScan 截图示例位于 [`examples/fingerprint.py`](./examples/fingerprint.py)。只设置 `ADSCRAWL_API_KEY` 时使用 `GLOBAL` 托管路由；设置 `ADSCRAWL_PROXY_SERVER` 后演示自定义代理。示例访问 [BrowserScan](https://www.browserscan.net/) 并保存 PNG，也可传入 [Pixelscan](https://pixelscan.net/) 或 [IPhey](https://iphey.com/) URL。

```bash
python examples/fingerprint.py
python examples/fingerprint.py https://pixelscan.net/ pixelscan.png
python examples/fingerprint.py https://iphey.com/ iphey.png
```

这些示例说明真实浏览器能够访问并渲染检测页面；具体评分以截图中网站显示的结果为准。

## SPA 提取与远程浏览器

```python
from adscrawl import AdsCrawl

client = AdsCrawl()
result = client.spa.extract({
    "url": "https://www.adscrawl.net",
    "fields": {
        "title": {"source": "dom", "selector": "h1", "value": "text", "required": True},
    },
})
print(result["data"], result["missingFields"])
```

安装 `adscrawl[playwright]` 后，可将 `client.cdp.create()` 返回的 `cdpBaseUrl` 传给 Playwright 的 `connect_over_cdp()`。务必在 `finally` 中调用 `client.cdp.close(session["sessionId"])`。完整示例见 [`examples/playwright_example.py`](./examples/playwright_example.py)。连接 URL 含 token，不要写入日志。

## 云浏览器与异步客户端

`client.cloud_browsers` 提供 `create/list/get/start/stop/launch`。API key 启动和一键创建每次都必须传顶层自定义 `proxy`。返回 `stopping` 时需继续查询直到 `stopped`；关闭查看页面不会自动停止实例。

```python
import asyncio
from adscrawl import AsyncAdsCrawl

async def main():
    async with AsyncAdsCrawl() as client:
        text = await client.markdown({"url": "https://www.adscrawl.net"})
        print(text)

asyncio.run(main())
```

异步客户端使用标准库线程执行 HTTP 请求。取消协程或请求超时不能证明远程任务已经停止。

## 错误与发布

错误类型包括 `AdsCrawlAPIError`、`AdsCrawlTimeoutError`、`AdsCrawlConnectionError` 和 `AdsCrawlResponseError`。SDK 会脱敏 API 错误体，不会自动重试计费请求或浏览器创建请求。

```bash
python -m unittest discover -s tests -v
python -m build
python -m twine check dist/*
```

PyPI 自动发布步骤见 [`RELEASING.md`](./RELEASING.md)。MIT 许可证。
