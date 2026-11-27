const project = "projects/RecoveryTest";
const input = "inspector-output/m36/recovery/structures/prefab/resources/ReferencePanel--37702bf02ffd.json";
const projectField = {key: "project", label: "Creator 工程目录", required: true};
const prefix = {key: "resourceRoot", label: "资源路径前缀", hint: "相对于工程 assets。点号代表 assets 根目录。"};
const tools = {
  compatibility: {
    title: "版本预检", action: "执行预检",
    description: "比较源引擎与目标编辑器版本，检查当前转换策略是否覆盖这一组合。",
    defaults: {sourceMode: "version", sourceEngine: "3.8.5", targetMode: "version", targetEditor: "3.8.8", project},
    fields: [
      {key: "sourceMode", label: "源版本来源", options: {version: "手动指定", structure: "M2 结构 JSON", manifest: "M2 资产清单"}},
      {key: "input", label: "M2 结构路径", placeholder: input, when: ["sourceMode", "structure"], required: true},
      {key: "manifest", label: "资产清单路径", placeholder: "inspector-output/m36/recovery/asset-manifest.json", when: ["sourceMode", "manifest"], required: true},
      {key: "sourceEngine", label: "源引擎版本", required: values => values.sourceMode === "version",
       hint: values => values.sourceMode === "version" ? "" : "留空则从文件读取。混合版本清单可在此指定来源。"},
      {key: "targetMode", label: "目标版本来源", options: {version: "手动指定", project: "从 Creator 工程读取"}},
      {key: "targetEditor", label: "目标编辑器版本", when: ["targetMode", "version"], required: true},
      {...projectField, when: ["targetMode", "project"]},
    ],
    metrics: data => [["源引擎", data.source_engine], ["目标编辑器", data.target_editor], ["待核验字段", data.unverified_properties.length]],
  },
  normalize: {
    title: "资源映射", action: "校验并规范化",
    description: "校验资源路径、Creator 导入元数据和 UUID，将 assets 或 files 格式统一为规范映射。",
    defaults: {project, resourceRoot: ".", mapping: "inspector-output/m36/maps/files-map.json"},
    fields: [projectField, prefix, {key: "mapping", label: "映射 JSON 路径", required: true},
      {key: "input", label: "M2 结构路径（可选）", placeholder: input, hint: "填写后同时检查结构中声明的资源引用。"}],
    metrics: data => [["有效条目", data.valid_entries], ["已匹配引用", data.bound_references.length],
      ["未解析引用", data.unresolved_references.length], ["异常条目", data.rejected.length]],
  },
  "bitmap-font": {
    title: "位图字体", action: "审计字体",
    description: "检查已导入的 .fnt、图集及纹理 UUID，查看 Creator 识别出的字形编码。",
    defaults: {project, resourceRoot: ".", asset: "M36Imported/PixelLab.fnt"},
    fields: [projectField, prefix, {key: "asset", label: "字体文件路径", required: true,
      hint: "相对于资源路径前缀。字体和图集须先在 Creator 中完成导入。"}],
    metrics: data => [["图集", data.atlas], ["字形数量", data.glyphs.length], ["字形编码", data.glyphs.join(" · ")]],
  },
};

const states = Object.fromEntries(Object.entries(tools).map(([key, tool]) => [key, {values: {...tool.defaults}}]));
const get = id => document.getElementById(id);
let selected = "compatibility";

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function showFields() {
  const {values} = states[selected];
  const fields = get("fields");
  fields.replaceChildren();
  for (const field of tools[selected].fields) {
    if (field.when && values[field.when[0]] !== field.when[1]) continue;
    const box = node("div", undefined, "field");
    const label = node("label", field.label);
    const control = node(field.options ? "select" : "input");
    label.htmlFor = control.id = "field-" + field.key;
    control.name = field.key;
    if (field.options) {
      for (const [value, title] of Object.entries(field.options)) {
        const option = node("option", title);
        option.value = value;
        control.append(option);
      }
    } else {
      control.required = typeof field.required === "function" ? field.required(values) : Boolean(field.required);
      control.placeholder = field.placeholder || "";
      control.spellcheck = false;
    }
    control.value = values[field.key] || "";
    control.addEventListener("input", () => {
      values[field.key] = control.value;
      if (field.options) {
        showFields();
        get(control.id).focus();
      }
    });
    box.append(label, control);
    const hint = typeof field.hint === "function" ? field.hint(values) : field.hint;
    if (hint) {
      const detail = node("small", hint);
      detail.id = control.id + "-hint";
      control.setAttribute("aria-describedby", detail.id);
      box.append(detail);
    }
    fields.append(box);
  }
}

function download(file) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(file.data, null, 2)], {type: "application/json"}));
  const anchor = node("a");
  anchor.href = url;
  anchor.download = file.path.split("/").at(-1);
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function collapsible(label, ...content) {
  const details = node("details");
  details.append(node("summary", label), ...content);
  return details;
}

function showResult() {
  const {pending, response} = states[selected];
  const status = get("status");
  const body = get("result-body");
  status.className = "status";
  get("run").disabled = Boolean(pending);
  get("reset").disabled = Boolean(pending);
  get("run-label").textContent = pending ? "正在执行…" : tools[selected].action;
  body.replaceChildren();
  if (pending || !response) {
    status.textContent = pending ? "运行中" : "未执行";
    const empty = node("div", undefined, "empty");
    const icon = node("span", pending ? "…" : "⌁");
    icon.setAttribute("aria-hidden", "true");
    empty.append(icon, node("div", pending ? "正在运行本地命令" : "执行后在此查看结果与报告"));
    body.append(empty);
    return;
  }
  const partial = selected === "normalize" && response.exitCode === 1 && response.files?.length;
  const success = response.exitCode === 0;
  status.textContent = success ? "已完成" : partial ? "有异常条目" : "执行失败";
  status.classList.add(success ? "good" : partial ? "warn" : "bad");
  if (response.files?.length) {
    const metrics = node("div", undefined, "metrics");
    for (const [label, value] of tools[selected].metrics(response.files[0].data)) {
      const metric = node("div", undefined, "metric");
      metric.append(node("strong", String(value)), node("span", label));
      metrics.append(metric);
    }
    body.append(metrics);
    for (const file of response.files) {
      const location = node("div", undefined, "file");
      const button = node("button", "下载 JSON", "secondary");
      button.type = "button";
      button.addEventListener("click", () => download(file));
      location.append(node("code", file.path), button);
      const label = file.path.endsWith("/normalized.json") ? "规范映射" : "诊断报告";
      body.append(collapsible(label, location, node("pre", JSON.stringify(file.data, null, 2))));
    }
  }
  if (response.error || response.stderr) body.append(node("p", response.error || response.stderr.trim(), "error"));
  if (response.stdout) body.append(collapsible("命令输出", node("pre", response.stdout)));
  if (response.command) body.append(collapsible("本次执行的命令", node("pre", response.command)));
}

function select(tool) {
  selected = tool;
  const {title, description} = tools[tool];
  get("title").textContent = get("crumb").textContent = title;
  get("description").textContent = description;
  for (const button of document.querySelectorAll("[data-tool]")) {
    if (button.dataset.tool === tool) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  showFields();
  showResult();
}

document.querySelectorAll("[data-tool]").forEach(button => button.addEventListener("click", () => select(button.dataset.tool)));
get("reset").addEventListener("click", () => {
  states[selected] = {values: {...tools[selected].defaults}};
  select(selected);
});
get("tool-form").addEventListener("submit", async event => {
  event.preventDefault();
  const tool = selected;
  const state = states[tool];
  if (state.pending) return;
  const values = Object.fromEntries(new FormData(event.currentTarget));
  state.pending = true;
  showResult();
  try {
    const response = await fetch("/api/run", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({tool, ...values}),
    });
    state.response = await response.json();
  } catch {
    state.response = {error: "无法连接本地工作台服务。请确认服务仍在运行。"};
  } finally {
    state.pending = false;
    if (selected === tool) showResult();
  }
});

select(selected);
