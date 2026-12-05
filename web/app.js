// 夜市街口图形界面前端：世界时钟、两种快进、摊位访问与目标展示。

const DAY = 1440;

const el = (id) => document.getElementById(id);
let previewDay = 0;

function hhmm(minuteOfDay) {
  const h = Math.floor(minuteOfDay / 60);
  const m = minuteOfDay % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function formatSchedule(stall) {
  const close = stall.close_min === DAY ? "24:00" : hhmm(stall.close_min);
  const span = stall.spans_midnight ? "（跨午夜）" : "";
  return `${hhmm(stall.open_min)} – ${close}${span}`;
}

async function post(path, body = {}) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "请求失败");
  return data;
}

function render(state) {
  el("save-name").textContent = state.save_name;
  el("clock-label").textContent = state.now_label;
  const openList = state.clock.open_stalls.join("、");
  el("open-now").textContent = openList ? `营业中：${openList}` : "当前无摊位营业";

  const tod = state.clock.minute_of_day;
  previewDay = state.clock.day;
  el("daylight").value = tod;
  el("sun").style.left = `${(tod / DAY) * 100}%`;
  el("daylight-fill").style.width = `${(tod / DAY) * 100}%`;
  updateDragPreview(tod, false);

  renderStalls(state);
  renderObjective(state);
  renderLedger(state);
}

function renderStalls(state) {
  const grid = el("stalls");
  grid.innerHTML = "";
  for (const [sid, st] of Object.entries(state.stalls)) {
    const def = state.stall_defs.find((d) => d.id === sid);
    const card = document.createElement("div");
    card.className = `stall ${st.is_open ? "open" : "closed"}`;
    card.id = `stall-${sid}`;
    card.innerHTML = `
      <div class="stall-head">
        <span class="stall-name">${st.name}</span>
        <span class="badge ${st.is_open ? "open" : "closed"}">${st.is_open ? "营业中" : "已闭店"}</span>
      </div>
      <div class="stall-meta">地方时 ${formatSchedule(def)} ｜ 容量 ${def.capacity} ｜ 每次补货 ${def.restock_qty}</div>
      <div class="stall-stats">
        <span>库存 <b>${st.inventory}</b></span>
        <span>累计售出 <b>${st.sold_total}</b></span>
        <span>补货次数 <b>${st.restock_count}</b></span>
        <span>结算次数 <b>${st.settle_count}</b></span>
        <span>访问次数 <b>${st.visits}</b></span>
      </div>
      <button data-visit="${sid}">访问摊位</button>`;
    grid.appendChild(card);
  }
  grid.querySelectorAll("[data-visit]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const state = await post("/api/visit", { stall_id: btn.dataset.visit });
      render(state);
      const card = el(`stall-${btn.dataset.visit}`);
      card.classList.remove("flash");
      void card.offsetWidth;
      card.classList.add("flash");
    });
  });
}

function renderObjective(state) {
  const obj = state.objective;
  el("obj-title").textContent = obj.title;
  el("obj-desc").textContent = obj.description;
  el("obj-fill").style.width = `${obj.ratio * 100}%`;
  el("obj-count").textContent =
    `补货进度 ${obj.total_restock} / ${obj.target_restock}${obj.done ? "（目标达成！）" : ""}`;
  const ul = el("obj-interpret");
  ul.innerHTML = "";
  for (const line of obj.interpretation) {
    const li = document.createElement("li");
    li.textContent = `${line.name}：${line.verdict}`;
    ul.appendChild(li);
  }
}

function renderLedger(state) {
  const ol = el("ledger");
  ol.innerHTML = "";
  for (const entry of [...state.ledger_tail].reverse()) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="${entry.kind}">[${entry.kind === "OPEN" ? "开店" : "闭店"}]</span>
      ${entry.at_label} ${entry.detail}（库存 ${entry.inventory_after}）`;
    ol.appendChild(li);
  }
}

async function refresh() {
  const res = await fetch("/api/state");
  render(await res.json());
}

function dragTarget() {
  return previewDay * DAY + Number(el("daylight").value);
}

async function updateDragPreview(tod, queryServer = true) {
  el("drag-label").textContent = `第${previewDay}日 ${hhmm(tod)}`;
  el("sun").style.left = `${(tod / DAY) * 100}%`;
  el("daylight-fill").style.width = `${(tod / DAY) * 100}%`;
  if (!queryServer) return;
  try {
    const { preview } = await post("/api/clock-drag", { target: previewDay * DAY + tod });
    const openList = preview.open_stalls.join("、");
    el("drag-open").textContent = openList ? `→ 该时刻营业：${openList}` : "→ 该时刻无摊位营业";
  } catch (err) {
    el("drag-open").textContent = err.message;
  }
}

el("daylight").addEventListener("input", () => {
  updateDragPreview(Number(el("daylight").value));
});

el("prev-day").addEventListener("click", () => {
  previewDay = Math.max(0, previewDay - 1);
  updateDragPreview(Number(el("daylight").value));
});
el("next-day").addEventListener("click", () => {
  previewDay += 1;
  updateDragPreview(Number(el("daylight").value));
});

document.querySelector(".controls").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button");
  if (!btn) return;
  try {
    let state;
    if (btn.dataset.action === "hour") state = await post("/api/advance", { hours: 1 });
    else if (btn.dataset.action === "replay") state = await post("/api/advance", { hours: 6 });
    else if (btn.dataset.action === "jump") state = await post("/api/jump", { target: dragTarget() });
    else if (btn.dataset.action === "save") state = await post("/api/save");
    render(state);
  } catch (err) {
    window.alert(err.message);
  }
});

refresh();
