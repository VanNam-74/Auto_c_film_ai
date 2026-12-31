"use strict";
const $ = (id) => document.getElementById(id);
const TOKEN = document.querySelector("meta[name=token]").content;
const PLAN = ["SHOT_LIST.txt", "SHOT_PLAN.txt", "ANH_KHOA_LIST.txt"];
const STEPS = ["MP01 Lập kế hoạch", "MP02 Tạo ảnh khóa", "MP03 Tạo ảnh phân cảnh", "MP04 Viết prompt video"];
const STAGES = ["Gom tài liệu", "Gửi lên ChatGPT", "Chờ ChatGPT viết", "Kiểm tra và lưu vào folder"];
const STAGES2 = ["Gom tài liệu", "Gửi lên ChatGPT", "Chờ ChatGPT tạo ảnh", "Lưu vào folder"];
const IMAGE_STEPS = {
  2: { name: "Bước 2/4: tạo ảnh khóa", folder: "locks", url: "/lock/", before: "Cần làm bước 1 trước", full: "Đã đủ ảnh khóa", one: "Ảnh khóa ", where: "02_LOCKS", docs: "Kèm ảnh gốc và ảnh khóa mà từng ASSET_ID yêu cầu" },
  3: { name: "Bước 3/4: tạo ảnh phân cảnh", folder: "shots", url: "/shot/", before: "Cần làm bước 1 trước", full: "Đã đủ ảnh phân cảnh", one: "Ảnh phân cảnh ", where: "03_SHOT_IMAGES", docs: "Kèm ảnh khóa và ảnh phân cảnh mà từng frame yêu cầu" },
  4: { name: "Bước 4/4: viết prompt video", folder: "video", url: "/shot/", before: "Cần làm bước 1 trước", full: "Đã đủ prompt video", one: "Ảnh START ", where: "04_VIDEO_PROMPTS", docs: "Kèm ảnh của shot, ảnh khóa và ảnh liên tục mà từng shot yêu cầu", text: true },
};
const IN = [["root", "Folder dự án", "Mỗi MV một folder riêng."], ["source", "Folder tài liệu (00_SOURCE)", "Kịch bản, Visual Bible, nhạc, ảnh hoặc video tham khảo."],
  ["prompts", "Folder chứa prompt MP01 đến MP04", "Tool lấy file có tên bắt đầu bằng MP01."], ["photos", "Folder ảnh gốc", "Bước 2 tìm ảnh gốc ở đây và trong 00_SOURCE."]];
const OUT = [["plan", "MP01: file kế hoạch", "SHOT_LIST, SHOT_PLAN, ANH_KHOA_LIST"], ["locks", "MP02: ảnh khóa", "Mỗi ASSET_ID một ảnh PNG."],
  ["shots", "MP03: ảnh phân cảnh", "Mỗi frame một ảnh PNG."], ["video", "MP04: prompt video", "Mỗi shot một file chữ, tên theo F01."]];
let state = null, tab = "SHOT_PLAN.txt", shownKey = "", skew = 0, oldRoot = "", offline = false, view = 0, picked = "", galleryKey = "", wasBusy = 0;

function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k in n ? (n[k] = v) : n.setAttribute(k, v);
  n.append(...kids.filter((x) => x != null));
  return n;
}
async function api(path, body) {
  const r = await fetch("/api/" + path, { method: body ? "POST" : "GET", headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  if (r.status === 403) { location.reload(); throw new Error("Đang tải lại trang"); }
  const data = await r.json().catch(() => ({ error: "Tool gặp lỗi. Xem cửa sổ đen của tool." }));
  if (!r.ok) throw new Error(data.error);
  return data;
}
const clock = (t) => new Date(t * 1000).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
const size = (n) => n > 1e6 ? (n / 1e6).toFixed(1).replace(".", ",") + " MB" : Math.max(1, Math.round(n / 1000)) + " KB";
const span = (s) => { s = Math.max(0, Math.floor(s)); return s < 60 ? s + " giây" : Math.floor(s / 60) + " phút " + (s % 60) + " giây"; };

function ask(title, body, buttons) {
  const d = $("dialog");
  $("dTitle").textContent = title; $("dBody").replaceChildren(...body);
  $("dButtons").replaceChildren(...buttons.map(([label, value, cls]) => el("button", { value, className: cls || "", textContent: label })));
  d.returnValue = ""; d.showModal();
  return new Promise((done) => d.addEventListener("close", () => done(d.returnValue), { once: true }));
}
const tell = (title, text) => ask(title, [el("p", { textContent: text })], [["Đóng", ""]]);
const run = (fn) => async (...a) => { try { await fn(...a); } catch (e) { await tell("Chưa làm được", e.message); } };
const list = (items) => el("ul", {}, ...items.map((t) => el("li", { textContent: t })));

const begin = run(async () => {
  const p = await api("prepare");
  if (p.problems.length) {
    const v = await ask("Chưa chạy được", [list(p.problems)], [["Đóng", ""], ["Mở Cài đặt", "go", "primary"]]);
    if (v === "go") location.hash = "cai-dat";
    return;
  }
  const body = [];
  if (p.resume.length) body.push(el("p", { textContent: "Làm tiếp từ lần trước. Đã có: " + p.resume.join(", ") + "." }));
  body.push(el("p", { textContent: "Các file sau sẽ được gửi lên ChatGPT:" }), list([p.prompt + " (prompt)", ...p.files.map((f) => f.name)]));
  if (p.note.trim()) body.push(el("p", { textContent: "Ghi chú: " + p.note }));
  body.push(el("p", { textContent: `Dùng ${p.model} qua gói ChatGPT, trừ vào hạn mức của gói.` }));
  if (state.flow && state.flow.mode === "auto") body.push(el("p", { textContent: "Đang chọn chạy tự động: xong bước 1, tool chạy luôn bước 2, 3 và 4 mà không hỏi lại." }));
  if (p.existing.length) body.push(el("p", { textContent: `01_PLAN đang có ${p.existing.join(", ")}. Khi làm xong, tool chuyển bản cũ vào _ARCHIVE rồi lưu bản mới.` }));
  if (p.notes.length) body.push(el("p", { textContent: "Lưu ý:" }), list(p.notes));
  const v = await ask("Chạy bước 1?", body, [["Để sau", ""], [p.existing.length ? "Gửi và thay bản cũ" : "Gửi", "go", "primary"]]);
  if (v === "go") { await api("start", { archive: true }); await tick(); }
});
const goNext = run(async () => { const n = view + 1; await api("start", { step: n }); view = n; bannerKey = shownKey = galleryKey = ""; await tick(); });
function nextButton() {
  const n = state["step" + (view + 1)];
  return view < 4 && n && n.status !== "done" && n.items.length && !(state.flow && state.flow.on) ? [["Duyệt, chạy bước " + (view + 1), goNext, "primary"]] : [];
}
const stop = run(async () => { await api("stop", {}); await tick(); });
const begin2 = run(async () => { await api("start", { step: view }); await tick(); });
const skip2 = run(async () => { await api("start", { step: view, skip: state["step" + view].failed }); await tick(); });
const skip = run(async () => { await api("skip", {}); await tick(); });

function banner(cls, title, text, items, ...buttons) {
  return el("div", { className: "banner " + cls }, el("div", {}, el("strong", { textContent: title }), text ? " " + text : null, items && items.length ? list(items) : null),
    buttons.length ? el("div", { className: "row" }, ...buttons.map(([t, fn, c]) => el("button", { textContent: t, onclick: fn, className: c || "" }))) : null);
}
let bannerKey = "", logKey = "";
function render() {
  if (!state.step2) { $("banners").replaceChildren(banner("bad", "Tool vừa được cập nhật.", "Đóng cửa sổ đen rồi mở lại Mo tool.bat.")); return; }
  if (!view) view = state.step4 && (state.step4.busy || (!state.step3.busy && state.step3.status === "done")) ? 4 : state.step3 && (state.step3.busy || (!state.step2.busy && state.step2.status === "done")) ? 3 : state.step2.busy || state.run.status === "done" ? 2 : 1;
  const busy = [state.run, state.step2, state.step3, state.step4].findIndex((x) => x && x.busy) + 1;
  if (busy && busy !== wasBusy) { view = busy; bannerKey = shownKey = galleryKey = ""; }
  wasBusy = busy;
  const f = state.flow, note = $("flowNote");
  note.hidden = !f; note.textContent = f ? (f.mode === "auto" ? (f.on ? (busy ? "Đang chạy tự động đến bước 4" : ["error", "manual"].includes((state["step" + view] || state.run).status) ? "Tự động, đang chờ bạn xử lý" : "Tự động, đang chuyển bước") : "Chế độ tự động") : "Duyệt từng bước") : "";
  strip();
  for (const id of ["reader", "files"]) $(id).hidden = view !== 1;
  for (const id of ["gallery", "docs"]) $(id).hidden = view === 1;
  $("project").textContent = state.project;
  $("stepName").textContent = view === 1 ? "Bước 1/4: lập kế hoạch" : IMAGE_STEPS[view].name;
  if (view > 1) return renderImages();
  const r = state.run, now = Date.now() / 1000 + skew, s = r.status;
  $("planPath").textContent = state.plan;
  document.title = (r.busy ? "Đang chạy" : s === "error" ? "Có lỗi" : "AI Film") + " | " + state.project;

  const b = $("main");
  b.hidden = s === "manual"; b.disabled = r.stopping || state.step2.busy || !!(state.step3 && state.step3.busy) || !!(state.step4 && state.step4.busy);
  b.className = r.busy ? "" : "primary";
  b.textContent = r.stopping ? "Đang dừng" : r.busy ? "Dừng" : s === "done" ? "Chạy lại bước 1" : s === "stopped" ? "Tiếp tục" : s === "error" ? "Thử lại" : "Bắt đầu bước 1";
  b.onclick = r.busy ? stop : begin;

  $("headline").textContent = r.busy ? (r.file ? "Đang viết " + r.file : "Đang kiểm tra 3 file") : { idle: "Sẵn sàng", done: "Đã có đủ 3 file kế hoạch", stopped: "Đang tạm dừng", error: "Dừng vì lỗi", manual: "Chờ 3 file bạn tự làm" }[s];
  const sum = r.summary, bits = [];
  if (r.busy && r.stage === 2) bits.push("Đã chờ " + span(now - r.since) + ". File dài có thể mất nhiều phút.");
  if (s === "done" && sum) bits.push(`${sum.shots} shot, ${sum.frames} frame, ${sum.locks} ảnh khóa.`);
  $("sub").textContent = bits.join(" ");
  $("stages").hidden = !r.busy; $("sources").hidden = r.busy;
  $("stages").replaceChildren(...STAGES.map((t, i) => el("li", { className: i < r.stage ? "past" : i === r.stage ? "cur" : "", textContent: t })));

  const next = s === "done" ? nextButton() : [];
  const key = JSON.stringify([1, s, r.error, r.warnings, offline, next.length, f_notice()]);
  if (key !== bannerKey) {
    bannerKey = key;
    const out = f_notice() ? [banner("warn", f_notice(), "")] : [];
    if (s === "stopped") out.push(banner("", "Đang tạm dừng.", "Bấm Tiếp tục để làm nốt, hoặc tự làm 3 file kế hoạch.", null, ["Bỏ qua, tôi tự làm", skip]));
    if (s === "error") out.push(banner("bad", "Bước 1 chưa xong.", r.error, null, ["Bỏ qua, tôi tự làm", skip]));
    if (s === "manual") out.push(banner("", "Đang chờ bạn.", "Lưu đủ SHOT_LIST.txt, SHOT_PLAN.txt và ANH_KHOA_LIST.txt vào " + state.plan + ", tool sẽ tự nhận.", null, ["Chạy bằng tool", begin]));
    if (s === "done") out.push(r.warnings.length ? banner("warn", `Cần xem lại ${r.warnings.length} điểm trước khi sang bước 2.`, "", r.warnings, ...next)
      : banner("ok", "Bước 1 đã xong.", "Mở từng file bên dưới để kiểm tra. Bạn có thể sửa hoặc lưu đè trực tiếp trong " + state.plan, null, ...next));
    $("banners").replaceChildren(...out);
  }
  showLog(r);

  $("tabs").replaceChildren(...PLAN.map((t) => el("button", { type: "button", textContent: t.replace(".txt", ""), "aria-pressed": String(t === tab), onclick: () => { tab = t; shownKey = ""; render(); } })));
  const vk = [tab, state.plan, s, r.staged, r.existing, JSON.stringify(r.seen), r.log.length && r.log[0].at].join("|");
  if (vk !== shownKey) { shownKey = vk; showText(tab, vk); }
}
const f_notice = () => (state.flow && state.flow.notice) || "";
function showLog(r) {
  const lk = JSON.stringify([view, r.log]);
  if (lk !== logKey) { logKey = lk; $("log").replaceChildren(...(r.log.length ? r.log.map((l) => el("div", {}, el("time", { textContent: clock(l.at) }), el("span", { textContent: l.text }))) : [el("div", { textContent: "Chưa có hoạt động nào." })])); }
}
function strip() {
  const a = state.run, c = state.step2, have = c.items.filter((i) => i.file).length, n = a.status === "done" ? 3 : a.done.length;
  const nums = [[n, 3], [have, c.items.length]];
  if (state.step3) nums.push([state.step3.items.filter((i) => i.file).length, state.step3.items.length]);
  if (state.step4) nums.push([state.step4.items.filter((i) => i.file).length, state.step4.items.length]);
  const key = JSON.stringify([view, nums]);
  if ($("steps").dataset.key === key) return;
  $("steps").dataset.key = key;
  $("steps").replaceChildren(...STEPS.map((t, i) => {
    const [x, y] = nums[i] || [0, 0], full = y && x === y;
    return el("li", { className: full ? "" : "on" }, el("div", { className: "bar" }, el("i", { style: `width:${y ? x / y * 100 : 0}%` })),
      el("div", {}, i < nums.length ? el("button", { className: "step", textContent: t, "aria-pressed": String(view === i + 1), onclick: () => { view = i + 1; bannerKey = shownKey = galleryKey = ""; render(); } }) : el("b", { className: "muted", textContent: t }),
        el("span", { className: "muted", textContent: i >= nums.length ? "Chưa làm" : y ? `${x}/${y}` : "Chưa có" })));
  }));
}
function renderImages() {
  const S = IMAGE_STEPS[view], unit = S.text ? "prompt" : "ảnh", others = [state.run, state.step2, state.step3, state.step4].filter((x) => x && x !== state["step" + view]);
  const r = state["step" + view], now = Date.now() / 1000 + skew, s = r.status, items = r.items, have = items.filter((i) => i.file), lack = items.filter((i) => !i.file);
  $("planPath").textContent = state[S.folder];
  document.title = (r.busy ? `${have.length}/${items.length}` : s === "error" ? "Có lỗi" : "AI Film") + " | " + state.project;
  const b = $("main");
  b.hidden = s === "done" || !items.length; b.disabled = r.stopping || others.some((x) => x.busy); b.className = r.busy ? "" : "primary";
  b.textContent = r.stopping ? "Đang dừng" : r.busy ? "Dừng" : s === "error" ? "Thử lại" : have.length || s === "stopped" ? "Tiếp tục" : "Bắt đầu bước " + view;
  b.onclick = r.busy ? stop : begin2;
  $("headline").textContent = !items.length ? S.before : r.busy ? (S.text ? "Đang viết " : "Đang tạo ") + (r.file || unit) : { idle: "Sẵn sàng", done: S.full, stopped: "Đang tạm dừng", error: "Dừng vì lỗi", manual: "Còn thiếu " + unit }[s];
  const bits = [];
  if (r.busy && r.stage === 2) bits.push("Đã chờ " + span(now - r.since) + ".");
  if (items.length) bits.push(`Có ${have.length}/${items.length} ${unit}.`);
  $("sub").textContent = bits.join(" ");
  $("stages").hidden = !r.busy; $("sources").hidden = r.busy;
  $("stages").replaceChildren(...(S.text ? STAGES : STAGES2).map((t, i) => el("li", { className: i < r.stage ? "past" : i === r.stage ? "cur" : "", textContent: t })));

  const next = s === "done" ? nextButton() : [];
  const key = JSON.stringify([view, s, r.error, lack.length, offline, next.length, r.failed, f_notice()]);
  if (key !== bannerKey) {
    bannerKey = key;
    const out = f_notice() ? [banner("warn", f_notice(), "")] : [];
    if (s === "done") out.push(banner("ok", `Bước ${view} đã xong.`, view < 4 ? "Xem lại kết quả. Muốn thay file nào thì lưu đè đúng tên vào " + state[S.folder] : "", null, ...next));
    if (s === "stopped") out.push(banner("", "Đang tạm dừng.", "Bạn có thể thay hoặc lưu đè file trong " + state[S.folder] + ", rồi bấm Tiếp tục.", null, ...(lack.some((i) => i.id === r.failed) ? [["Bỏ qua " + r.failed, skip2]] : [])));
    if (s === "error") out.push(banner("bad", "Dừng ở " + r.failed + ".", r.error, null, ["Bỏ qua, tôi tự làm", skip2]));
    if (s === "manual") out.push(banner("warn", "Còn thiếu " + unit + ".", "Lưu file đúng tên ID vào " + state[S.folder] + " rồi bấm Tiếp tục. Tool tự nhận file.", lack.map((i) => i.id + (i.wait.length ? ", cần có trước: " + i.wait.join(", ") : ""))));
    $("banners").replaceChildren(...out);
  }
  showLog(r);
  const gk = JSON.stringify([view, items, r.file, r.docs, picked]);
  if (gk === galleryKey) return;
  galleryKey = gk;
  $("docs").replaceChildren(...r.docs.map((d) => el("li", { className: d.ok ? "" : "miss", textContent: d.ok ? d.name : "Thiếu " + d.name })),
    el("li", { className: "muted", textContent: S.docs }));
  const src = (i) => `${S.url}${encodeURIComponent(i.id)}?k=${encodeURIComponent(TOKEN)}&v=${i.at}`;
  const cur = items.find((i) => i.id === picked && i.file) || [...have].sort((x, y) => y.at - x.at)[0];
  $("big").hidden = !cur;
  if (cur && $("big").getAttribute("src") !== src(cur)) { $("big").src = src(cur); $("big").alt = S.one + cur.id; }
  $("bigName").textContent = cur ? cur.file : "Chưa có " + unit + " nào"; $("bigNote").textContent = cur ? "Lưu lúc " + clock(cur.at) : (S.text ? "Prompt" : "Ảnh") + " sẽ hiện ở đây ngay khi xong.";
  $("prompt").hidden = $("copyRow").hidden = !(S.text && cur); $("copied").textContent = "";
  if (S.text && cur) showPrompt(cur.id);
  $("thumbs").replaceChildren(...items.map((i) => el("li", {}, el("button", { type: "button", disabled: !i.file && r.busy && r.file === i.id, title: i.file ? "" : "Bấm để lấy prompt tự làm", "aria-pressed": String(cur && cur.id === i.id), onclick: () => { if (!i.file) return byHand(i.id); picked = i.id; render(); } },
    i.file ? el("img", { src: src(i), alt: "", loading: "lazy" }) : r.busy && r.file === i.id ? el("span", { className: "blank", textContent: S.text ? "Đang viết" : "Đang tạo" })
      : el("span", { className: "blank" + (i.skipped ? " skipped" : "") }, el("b", { textContent: i.skipped ? "Bỏ qua" : "Chưa có" }), el("small", { textContent: "Bấm lấy prompt" })), el("span", { textContent: i.id })))));
}
const byHand = run(async (id) => {
  const step = view, m = await api(`manual?step=${step}&id=${encodeURIComponent(id)}`);
  const copied = await navigator.clipboard.writeText(m.command).then(() => true, () => false);
  const groups = {};
  for (const f of m.files) (groups[f.folder] = groups[f.folder] || []).push(f.name);
  const note = el("span", { className: "ok", textContent: copied ? "Đã chép prompt, dán vào ChatGPT là được." : "" });
  const body = [m.why ? el("div", { className: "banner bad" }, el("div", {}, el("strong", { textContent: "Vì sao tool không làm được:" }), el("pre", { className: "why", textContent: m.why }))) : null,
    el("h3", { textContent: "1. Prompt" }), el("pre", { textContent: m.command, tabIndex: 0 }),
    el("div", { className: "row" }, el("button", { type: "button", textContent: "Chép prompt", onclick: run(async () => { await navigator.clipboard.writeText(m.command); note.textContent = "Đã chép prompt, dán vào ChatGPT là được."; }) }), note),
    el("h3", { textContent: `2. Đính kèm ${m.files.length} file` }), list(Object.entries(groups).map(([k, v]) => k + ": " + v.join(", "))),
    m.missing.length ? el("p", { className: "miss", textContent: "Còn thiếu ảnh: " + m.missing.join(", ") }) : null,
    el("h3", { textContent: "3. Lưu kết quả đúng tên này" }), el("pre", { textContent: m.save, tabIndex: 0 })].filter(Boolean);
  const v = await ask("Tự làm " + id, body, [["Đóng", ""], ...(m.skipped && !state["step" + step].busy ? [["Để tool làm lại", "retry"]] : [])]);
  if (v === "retry") { await api("retry", { step, id }); galleryKey = ""; await tick(); }
});
async function showPrompt(id) {
  try {
    const d = await api("prompt?id=" + encodeURIComponent(id));
    if ($("bigName").textContent.startsWith(id + ".") && $("prompt").textContent !== d.text) { $("prompt").textContent = d.text; $("prompt").scrollTop = 0; }
  } catch { galleryKey = ""; }
}
$("copy").onclick = run(async () => {
  await navigator.clipboard.writeText($("prompt").textContent.replace(/^[\s\S]*?VIDEO PROMPT[^\n]*:\s*/, "").trim());
  $("copied").textContent = "Đã chép";
});
async function showText(name, key) {
  try {
    const d = await api("plan?name=" + encodeURIComponent(name));
    if (key !== shownKey) return;
    const p = $("text"), text = d.text || "Chưa có nội dung. File sẽ hiện ở đây khi ChatGPT viết xong.";
    if (p.textContent !== text) { p.textContent = text; p.scrollTop = 0; }
    $("textName").textContent = name; $("textNote").textContent = d.note;
  } catch { shownKey = ""; }
}
async function loadFiles(d) {
  d = d || await api("files");
  $("files").replaceChildren(...(d.files.length ? d.files.map((f) => el("li", {},
    el("label", {}, el("input", { type: "checkbox", checked: f.send, disabled: !f.kind, onchange: run(async (e) => { try { await loadFiles(await api("files", { name: f.name, send: e.target.checked })); } catch (x) { await loadFiles(); throw x; } }) }),
      el("span", { textContent: f.name }, el("small", { textContent: size(f.size) + (f.why ? ". " + f.why : "") }))),
    f.kind ? el("button", { className: "link", textContent: "Xem", "aria-label": "Xem " + f.name, onclick: run(async () => { const p = await api("preview?name=" + encodeURIComponent(f.name)); await ask(f.name, [el("pre", { textContent: p.text, tabIndex: 0 })], [["Đóng", ""]]); }) }) : null)) : [el("li", { textContent: "Chưa có file nào trong " + d.folder })]));
}
async function tick() {
  try {
    const was = state && state.run.busy;
    state = await api("state"); skew = state.run.now - Date.now() / 1000;
    if (offline) { offline = false; bannerKey = ""; }
    render();
    if (was && !state.run.busy) await loadFiles();
  } catch (e) {
    if (!offline) { offline = true; bannerKey = ""; $("banners").replaceChildren(banner("bad", "Mất kết nối với tool.", "Kiểm tra cửa sổ đen của tool còn mở không, hoặc mở lại Mo tool.bat.")); }
  }
}

function pathField([key, label, hint], value, missing) {
  const input = el("input", { id: "p_" + key, className: "mono", value, spellcheck: false });
  if (key === "root") input.addEventListener("change", rebase);
  const btn = el("button", { type: "button", textContent: "Chọn", "aria-label": "Chọn " + label, onclick: run(async () => { const d = await api("pick", { start: input.value }); if (d.path) { input.value = d.path; if (key === "root") rebase(); } }) });
  const gone = missing.includes(key) && ["root", "source", "prompts"].includes(key);
  return el("div", { className: "field" }, el("label", { htmlFor: input.id, textContent: label }), el("div", { className: "row" }, input, btn), el("small", { className: gone ? "miss" : "", textContent: gone ? "Không thấy folder này trên máy." : hint }));
}
function rebase() {
  const root = $("p_root").value.trim().replace(/[\\/]+$/, "");
  for (const [k] of [...IN, ...OUT]) { const i = $("p_" + k); if (k !== "root" && i.value.toLowerCase().startsWith(oldRoot.toLowerCase() + "\\")) i.value = root + i.value.slice(oldRoot.length); }
  oldRoot = root;
}
function fillSettings(d) {
  const s = d.settings; oldRoot = s.paths.root;
  $("inPaths").replaceChildren(...IN.map((f) => pathField(f, s.paths[f[0]], d.missing)));
  $("outPaths").replaceChildren(...OUT.map((f) => pathField(f, s.paths[f[0]], d.missing)));
  $("model").replaceChildren(...Object.entries(d.models).map(([id, m]) => el("option", { value: id, textContent: m })));
  $("effort").replaceChildren(...d.efforts.map((e) => el("option", { value: e, textContent: { low: "Thấp", medium: "Vừa", high: "Cao", xhigh: "Rất cao" }[e] })));
  for (const k of ["note", "command", "command2", "command3", "command4", "model", "effort", "retries"]) $(k).value = s[k] ?? "";
  document.querySelector(`[name=flow][value=${s.flow || "review"}]`).checked = true;
  $("account").textContent = d.signed_in ? "Đã đăng nhập ChatGPT." : "Chưa đăng nhập ChatGPT. Chạy file Dang nhap ChatGPT.bat trong folder của tool.";
}
function saved(text, err) { $("saved").textContent = text; $("saved").className = err ? "err" : ""; }
$("form").addEventListener("input", () => saved(""));
$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (document.activeElement === $("p_root")) rebase();
  const paths = Object.fromEntries([...IN, ...OUT].map(([k]) => [k, $("p_" + k).value]));
  try {
    fillSettings(await api("settings", { flow: document.querySelector("[name=flow]:checked").value, paths, note: $("note").value, command: $("command").value, command2: $("command2").value, command3: $("command3").value, command4: $("command4").value, model: $("model").value, effort: $("effort").value, retries: +$("retries").value }));
    saved("Đã lưu"); shownKey = bannerKey = galleryKey = ""; view = 0; await tick();
  } catch (x) { saved(x.message, true); }
});
document.querySelectorAll("[data-open]").forEach((b) => b.onclick = run(() => api("open", { key: b.dataset.open })));

$("openOut").onclick = run(() => api("open", { key: view === 1 ? "plan" : IMAGE_STEPS[view].folder }));

const route = run(async () => {
  const cfg = location.hash === "#cai-dat";
  $("watch").hidden = cfg; $("settings").hidden = !cfg; $("main").style.display = cfg ? "none" : "";
  $("nav").textContent = cfg ? "Về màn theo dõi" : "Cài đặt"; $("nav").href = cfg ? "#" : "#cai-dat";
  saved("");
  if (cfg) fillSettings(await api("settings")); else await loadFiles();
});
addEventListener("hashchange", route);
addEventListener("focus", () => { if (location.hash !== "#cai-dat") loadFiles().catch(() => {}); });
(async () => { await tick(); await route(); setInterval(tick, 1000); })();
