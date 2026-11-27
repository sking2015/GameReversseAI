// Verify the original Pixel Lab sample in a browser against the local build.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { withBuild } = require("./m3_preview.cjs");

function inspectPanel(cc, panel) {
    const title = panel.getChildByName("ReferenceTitle");
    const label = title.getComponent(cc.Label);
    const action = panel.getChildByName("Flow").getChildByName("Action");
    const button = action.getComponent(cc.Button);
    const icon = panel.getChildByName("GeometryIcon");
    const nested = panel.getChildByName("NestedBadge");
    const frame = label.font?.spriteFrame;
    const atlasSize = frame?.originalSize;
    return {
        children: panel.children.map(node => node.name),
        text: label.string,
        font: label.font?.uuid,
        bitmap: label.font instanceof cc.BitmapFont,
        glyphs: Object.keys(label.font?.fntConfig?.fontDefDictionary || {}),
        textureSize: atlasSize ? [atlasSize.width, atlasSize.height] : null,
        systemFont: label.useSystemFont,
        anchor: [title.getComponent(cc.UITransform).anchorX, title.getComponent(cc.UITransform).anchorY],
        opacityEnabled: title.getComponent(cc.UIOpacity).enabled,
        buttonTarget: button.target?.name,
        buttonTargetIsIcon: button.target === icon,
        spriteFrame: icon.getComponent(cc.Sprite).spriteFrame?.uuid,
        nestedPosition: nested ? [nested.position.x, nested.position.y, nested.position.z] : null,
        nestedSpriteFrame: nested?.getComponent(cc.Sprite)?.spriteFrame?.uuid,
        nestedAsset: nested?.prefab?.asset?.uuid ?? null,
    };
}

async function preview(build, output, prefabPath, fontUuid, badgeUuid) {
    await withBuild(build, async (page, errors) => {
        const result = await page.evaluate(async ({ prefabPath, inspectSource }) => {
            const cc = await System.import("cc");
            const inspectPanel = Function("return (" + inspectSource + ")")();
            const deadline = performance.now() + 35000;
            let panel;
            while (!panel && performance.now() < deadline) {
                panel = cc.director.getScene()?.getChildByName("Canvas")?.getChildByName("ReferencePanel");
                if (!panel) await new Promise(resolve => setTimeout(resolve, 100));
            }
            if (!panel) throw new Error("Creator did not start the Pixel Lab scene");
            const prefab = await new Promise((resolve, reject) => cc.resources.load(prefabPath, cc.Prefab,
                (error, asset) => error ? reject(error) : resolve(asset)));
            const node = cc.instantiate(prefab);
            const details = { scene: inspectPanel(cc, panel), prefab: inspectPanel(cc, node) };
            node.destroy();
            return details;
        }, { prefabPath, inspectSource: inspectPanel.toString() });
        await page.screenshot({ path: path.join(output, "preview.png") });
        fs.writeFileSync(path.join(output, "preview-verification.json"), JSON.stringify({ ...result, errors }, null, 2));
        assert.deepEqual(errors, []);
        for (const state of Object.values(result)) {
            assert.deepEqual(state.children, ["ReferenceTitle", "Flow", "WidgetReference", "GeometryIcon", "NestedBadge"]);
            assert.equal(state.font, fontUuid);
            assert.equal(state.bitmap, true);
            assert.deepEqual(state.glyphs, ["65", "66", "76"]);
            assert.deepEqual(state.textureSize, [64, 32]);
            assert.equal(state.systemFont, false);
            assert.equal(state.text, "LAB");
            assert.deepEqual(state.anchor, [0.5, 0.5]);
            assert.equal(state.opacityEnabled, false);
            assert.equal(state.buttonTargetIsIcon, true);
            assert.ok(state.spriteFrame);
            assert.equal(state.nestedSpriteFrame, state.spriteFrame);
            assert.deepEqual(state.nestedPosition, [145, 30, 0]);
            assert.equal(state.nestedAsset, badgeUuid);
        }
        console.log(JSON.stringify(result));
    });
}

if (require.main === module) {
    preview(...process.argv.slice(2)).catch(error => {
        console.error(error);
        process.exitCode = 1;
    });
}
module.exports = { inspectPanel };
