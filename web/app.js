/* TBH小助手 界面逻辑
 *
 * 数据方向：Python 侧每 400ms 被轮询一次（api.snapshot），
 * 用户操作走 api.* ，改完设置立刻生效，不用重启。
 */
"use strict";

const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

const S = {
  cfg: null,          // 最后一次从 Python 拿到的配置
  filled: false,      // 设置页是否已经填过（填过一次就不再覆盖用户输入）
  running: false,
  paused: false,
  phase: "空闲",
};

/* ---------------- 页签 ---------------- */
document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
    document.querySelectorAll(".page").forEach((p) =>
      p.classList.toggle("on", p.id === "page-" + t.dataset.page));
    $("foot").style.display = t.dataset.page === "set" ? "flex" : "none";
  };
});

/* ---------------- 窗口按钮 ---------------- */
$("mini").onclick = () => api().window_action("minimize");
$("quit").onclick = () => api().window_action("close");
$("pin").onclick = async () => {
  const on = await api().window_action("topmost");
  $("pin").classList.toggle("on", !!on);
};
$("drag").addEventListener("mousedown", (e) => {
  if (e.target.closest("button")) return;
  api().drag_start();
});

/* ---------------- 开始 / 停止 / 自检 ---------------- */
$("go").onclick = async () => {
  const r = await api().toggle_run();
  if (r) applyRun(r);
};
$("stop").onclick = async () => {
  const r = await api().stop();
  if (r) applyRun(r);
};
$("check").onclick = () => api().self_check();

function applyRun(r) {
  S.running = !!r.running;
  S.paused = !!r.paused;
  $("go").textContent = S.running ? (S.paused ? "继续  F10" : "暂停  F10") : "开始  F10";
}

/* ---------------- 开关 ---------------- */
$("sw-chest").onclick = async () => {
  const on = !$("sw-chest").classList.contains("on");
  $("sw-chest").classList.toggle("on", on);
  api().set_toggle("chest", on);
};
$("sw-corrupt").onclick = async () => {
  const on = !$("sw-corrupt").classList.contains("on");
  $("sw-corrupt").classList.toggle("on", on);
  api().set_toggle("corrupt", on);
};

/* ---------------- 设置：数值 ---------------- */
document.querySelectorAll("[data-num]").forEach((b) => {
  b.onclick = () => {
    const key = b.dataset.num;
    const step = Number(b.dataset.step);
    const el = $({ low: "n-low", high: "n-high", strength: "n-strength",
                   every: "n-every", read: "n-read" }[key]);
    const v = Math.max(0, Number(el.textContent) + step);
    el.textContent = v;
    const patch = {
      low: { pollution: { low: v } },
      high: { pollution: { return: v } },
      strength: { plague: { strength: v } },
      every: { corrupt: { every_minutes: v } },
      read: { pollution: { read_every: v } },
    }[key];
    push(patch);
  };
});

function push(patch) {
  if (!patch) return;
  api().save_config(patch);
}

/* ---------------- 设置：分段按钮 ---------------- */
function seg(id, onPick) {
  const box = $(id);
  box.querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      onPick(b.dataset.v);
    };
  });
}
seg("seg-diff", (v) => push({ farm: { difficulty: v } }));
seg("seg-chap", (v) => {
  push({ farm: { chapter: Number(v) } });
  fillStages(Number(v));
  push({ farm: { stage: 1 } });
});
seg("seg-plague", (v) => push({ plague: { difficulty: v } }));
seg("seg-theme", (v) => {
  document.documentElement.setAttribute("data-theme", v);
  push({ window: { theme: v } });
});

$("stage").onchange = () => {
  const [c, s] = $("stage").value.split("-");
  push({ farm: { chapter: Number(c), stage: Number(s) } });
};

/* ---------------- 设置：稀有度 ---------------- */
const RARITY_COLORS = { 灰: "#8B8579", 绿: "#6E9B5E", 蓝: "#5C8BB8", 金: "#D4A53A", 红: "#B8502C" };
document.querySelectorAll("#chips button").forEach((b) => {
  b.onclick = () => {
    const on = !b.classList.contains("on");
    paintChip(b, on);
    const picked = [...document.querySelectorAll("#chips button.on")].map((x) => x.dataset.r);
    push({ corrupt: { rarities: picked } });
  };
});
function paintChip(b, on) {
  b.classList.toggle("on", on);
  b.style.background = on ? RARITY_COLORS[b.dataset.r] : "transparent";
  b.style.borderColor = on ? "transparent" : "";
}

/* ---------------- 保存 / 恢复默认 ---------------- */
$("save").onclick = () => api().flush();
$("reset").onclick = async () => {
  const cfg = await api().reset_config();
  fillSettings(cfg, true);
  toast("已恢复默认");
};

/* ---------------- 填设置 ---------------- */
function fillStages(ch) {
  const sel = $("stage");
  const cur = S.cfg ? `${S.cfg.farm.chapter}-${S.cfg.farm.stage}` : "";
  sel.innerHTML = "";
  for (let i = 1; i <= 10; i++) {
    const o = document.createElement("option");
    o.value = `${ch}-${i}`;
    o.textContent = `${ch}-${i}`;
    if (`${ch}-${i}` === cur) o.selected = true;
    sel.appendChild(o);
  }
}

function fillSettings(cfg, force) {
  if (S.filled && !force) return;
  S.filled = true;
  S.cfg = cfg;
  document.documentElement.setAttribute("data-theme", cfg.window.theme || "light");
  $("n-low").textContent = cfg.pollution.low;
  $("n-high").textContent = cfg.pollution.return;
  $("n-strength").textContent = cfg.plague.strength;
  $("n-every").textContent = cfg.corrupt.every_minutes;
  $("n-read").textContent = Math.round(cfg.pollution.read_every);

  pick("seg-diff", cfg.farm.difficulty);
  pick("seg-chap", String(cfg.farm.chapter));
  pick("seg-plague", cfg.plague.difficulty);
  pick("seg-theme", cfg.window.theme || "light");
  fillStages(cfg.farm.chapter);
  $("stage").value = `${cfg.farm.chapter}-${cfg.farm.stage}`;

  document.querySelectorAll("#chips button").forEach((b) => {
    paintChip(b, (cfg.corrupt.rarities || []).includes(b.dataset.r));
  });

  $("sw-chest").classList.toggle("on", !!cfg.chest.enabled);
  $("sw-corrupt").classList.toggle("on", !!cfg.corrupt.enabled);
  $("corrupt-sub").textContent =
    `每 ${cfg.corrupt.every_minutes} 分钟进魔方，腐蚀到没有可腐蚀的装备`;
}

function pick(id, v) {
  $(id).querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
}

/* ---------------- 状态刷新 ---------------- */
const PHASE_CHIP = {
  "空闲": "", "监控中": "run", "已暂停": "warn", "导航": "run",
  "腐蚀": "warn", "刷装备": "run", "瘟疫本": "warn",
};

function fmtClock(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = String(Math.floor(sec / 3600)).padStart(2, "0");
  const m = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

function render(st) {
  if (!st) return;
  if (st.config) fillSettings(st.config, false);

  applyRun(st);
  S.phase = st.phase;

  // 胶囊
  const chip = $("chip");
  chip.className = "chip " + (PHASE_CHIP[st.phase] || "");
  $("chiptext").textContent = st.phase || "空闲";
  $("chipsub").textContent = st.sub || "";

  // 污染度
  const high = Number(st.config.pollution.return);
  const low = Number(st.config.pollution.low);
  const max = Math.max(600, high * 1.5);
  const p = st.pollution;
  $("pv").textContent = p == null ? "--" : Math.round(p);
  $("pmax").textContent = Math.round(max);
  $("rl").textContent = low;
  $("rh").textContent = high;
  $("mklv").textContent = low;
  $("mkhv").textContent = high;
  $("mkl").style.left = (low / max * 100) + "%";
  $("mkh").style.left = (high / max * 100) + "%";
  const fill = $("fill");
  if (p == null) {
    fill.style.width = "0%";
  } else {
    fill.style.width = Math.min(100, p / max * 100) + "%";
    fill.style.background = p >= high ? "var(--amber)" : p < low ? "var(--danger)" : "var(--accent)";
  }
  $("pd").textContent = st.pollution_delta == null ? "" :
    (st.pollution_delta > 0 ? "+" : "") + st.pollution_delta + " / 次";

  // 统计
  $("uptime").textContent = "本次 " + fmtClock(st.uptime || 0);
  $("st-farm").innerHTML = `${st.stats.chests_farm || 0}<small>个</small>`;
  $("st-plague").innerHTML = `${st.stats.chests_plague || 0}<small>个</small>`;
  $("st-gain").textContent = (st.stats.corrupt_gain > 0 ? "+" : "") + (st.stats.corrupt_gain || 0);

  // 自动腐蚀倒计时
  const cd = $("cd");
  if (!st.config.corrupt.enabled) {
    cd.textContent = "已关闭";
    cd.style.opacity = 0.45;
  } else if (st.next_corrupt != null && st.running) {
    cd.textContent = fmtClock(st.next_corrupt).slice(3);
    cd.style.opacity = 1;
  } else {
    cd.textContent = "";
  }
  cd.style.display = cd.textContent ? "inline-block" : "none";

  renderLogs(st.logs || []);
}

/* 日志只追加新行，不整块重画：重画会把用户正选中的文字清掉，就没法复制了。
 * Python 侧每条日志带自增 id，这里记住最后画到哪条。
 * 新行来时如果本来就停在底部就跟着滚到底；往上翻着看的时候不打扰。
 */
const LOG_KEEP = 200;
let logLastId = 0;

function renderLogs(lines) {
  const box = $("log");
  const fresh = lines.filter((l) => (l.id || 0) > logLastId);
  if (!fresh.length) return;
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 8;
  const frag = document.createDocumentFragment();
  for (const l of fresh) {
    const cls = l.tag === "warn" ? "warn" : l.tag === "err" ? "err" : "";
    const d = document.createElement("div");
    if (cls) d.className = cls;
    d.innerHTML = `<span class="dim">${escapeHtml(l.t)}</span> ${escapeHtml(l.text)}`;
    frag.appendChild(d);
    logLastId = l.id || logLastId;
  }
  box.appendChild(frag);
  while (box.childElementCount > LOG_KEEP) box.removeChild(box.firstChild);
  if (atBottom) box.scrollTop = box.scrollHeight;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
}

function toast(text) {
  const d = document.createElement("div");
  d.textContent = text;
  d.style.cssText = "position:fixed;left:50%;bottom:20px;transform:translateX(-50%);" +
    "background:var(--ink);color:var(--page);font-size:12px;padding:6px 14px;border-radius:8px;z-index:9";
  document.body.appendChild(d);
  setTimeout(() => d.remove(), 1400);
}

/* ---------------- 轮询 ---------------- */
async function poll() {
  try {
    const st = await api().snapshot();
    render(st);
  } catch (e) {
    /* 窗口正在关的时候会报错，忽略 */
  }
  setTimeout(poll, 400);
}

window.addEventListener("pywebviewready", () => {
  $("sw-chest").classList.remove("on");
  $("sw-corrupt").classList.remove("on");
  poll();
});
