import { chromium } from "playwright";

const browser = await chromium.launch({
    channel: "chrome",
    headless: false,
});

const page = await browser.newPage({
    viewport: {
        width: 1280,
        height: 900,
    },
});

// 记录 JavaScript 异常
page.on("pageerror", (error) => {
    console.log("[JS ERROR]", error.message);
});

// 记录网络请求失败
page.on("requestfailed", (request) => {
    console.log("[REQUEST FAILED]", request.url(), request.failure()?.errorText);
});

try {
    console.log("正在访问目标网页...");

    const response = await page.goto("https://jiligames.com/PlusIntro/197?showGame=true", {
        waitUntil: "domcontentloaded",
        timeout: 60000,
    });

    console.log("[HTTP STATUS]", response?.status());
    console.log("[PAGE URL]", page.url());
    console.log("页面访问成功，请观察游戏运行状态");
} catch (error) {
    console.log("[NAVIGATION ERROR]", error.message);
}

// 保持浏览器运行，方便人工检查
console.log("浏览器将保持打开，按 Ctrl+C 结束");

await new Promise((resolve) => {
    browser.on("disconnected", resolve);
});
