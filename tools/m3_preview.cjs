// Render only a locally built, original RecoveryTest artifact.
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { chromium } = require("playwright");

async function withBuild(build, inspect) {
    const root = path.resolve(build);
    const types = { ".html": "text/html", ".js": "text/javascript", ".json": "application/json",
        ".css": "text/css", ".png": "image/png", ".wasm": "application/wasm" };
    const server = http.createServer((req, res) => {
        const route = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
        const file = path.resolve(root, "." + (route === "/" ? "/index.html" : route));
        if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
            res.writeHead(404).end();
            return;
        }
        res.writeHead(200, { "Content-Type": types[path.extname(file)] || "application/octet-stream" });
        fs.createReadStream(file).pipe(res);
    });
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    let browser;
    try {
        browser = await chromium.launch({ channel: "chrome", headless: true,
            args: ["--enable-unsafe-swiftshader"] });
        const page = await browser.newPage({ viewport: { width: 920, height: 740 } });
        const base = "http://127.0.0.1:" + server.address().port;
        const errors = [];
        page.on("pageerror", error => errors.push(error.message));
        await page.route("**/*", route => route.request().url().startsWith(base + "/")
            ? route.continue() : route.abort());
        await page.goto(base);
        await page.waitForFunction(() => typeof System?.import === "function");
        return await inspect(page, errors);
    } finally {
        if (browser) await browser.close();
        server.close();
    }
}

async function preview(build, output, prefabPath) {
    await withBuild(build, async (page, errors) => {
        const scene = await page.evaluate(async (prefabPath) => {
            const { director, Sprite, Label, resources, Prefab, instantiate } = await System.import("cc");
            let scene = null;
            const deadline = performance.now() + 35000;
            while (performance.now() < deadline) {
                scene = director.getScene();
                if (scene?.getChildByName("Canvas")?.getChildByName("ReferencePanel")) break;
                await new Promise(resolve => setTimeout(resolve, 100));
            }
            if (!scene) throw new Error("Creator did not start the scene");
            const panel = scene.getChildByName("Canvas").getChildByName("ReferencePanel");
            const details = {
                scene: scene.name,
                nodes: (function count(node) { return 1 + node.children.reduce((n, child) => n + count(child), 0); })(scene),
                label: panel.getChildByName("ReferenceTitle").getComponent(Label).string,
                spriteFrame: panel.getChildByName("GeometryIcon").getComponent(Sprite).spriteFrame?.uuid,
            };
            if (prefabPath) {
                const prefab = await new Promise((resolve, reject) => resources.load(prefabPath, Prefab,
                    (error, asset) => error ? reject(error) : resolve(asset)));
                const instance = instantiate(prefab);
                details.prefabNodes = (function count(node) {
                    return 1 + node.children.reduce((n, child) => n + count(child), 0);
                })(instance);
                details.prefabSpriteFrame = instance.getChildByName("GeometryIcon").getComponent(Sprite).spriteFrame?.uuid;
                instance.destroy();
            }
            return details;
        }, prefabPath);
        await page.screenshot({ path: path.join(output, "preview.png") });
        fs.writeFileSync(path.join(output, "preview-verification.json"), JSON.stringify({ scene, errors }, null, 2));
        if (errors.length || !scene.spriteFrame || scene.nodes !== 9 || scene.label !== "Recovery geometry lab"
            || (prefabPath && (scene.prefabNodes !== 6 || scene.prefabSpriteFrame !== scene.spriteFrame))) {
            throw new Error(JSON.stringify({ scene, errors }));
        }
        console.log(JSON.stringify(scene));
    });
}

if (require.main === module) {
    preview(process.argv[2], process.argv[3], process.argv[4]).catch(error => {
        console.error(error);
        process.exitCode = 1;
    });
}
module.exports = { withBuild };
