const state = {
  meta: { statuses: [], cost_types: [], price_segments: [], roles: {} },
  user: null,
  permissions: new Set(),
  modules: new Set(),
  allCars: [],
  carList: [],
  inventory: [],
  inventorySummary: {},
  costs: [],
  sales: [],
  users: [],
  agentConversations: [],
  agentConversationId: null,
  agentStatus: null,
  marketData: null,
  agentBusy: false,
  toastTimer: null,
  requestController: new AbortController(),
};

const ROLE_UI = {
  admin: { name: "老板工作台", description: "门店经营、库存与财务总览" },
  operator: { name: "销售工作台", description: "车辆录入、库存跟进与 AI 估价" },
  viewer: { name: "只读工作台", description: "浏览授权车辆与库存信息" },
};

const VIEW_CONFIG = {
  workbench: ["Sales Workspace", "销售工作台"],
  dashboard: ["Dashboard", "经营看板"],
  cars: ["Vehicle Records", "车辆档案"],
  inventory: ["Inventory", "库存管理"],
  costs: ["Costs", "成本费用"],
  sales: ["Sales", "销售记录"],
  stats: ["Profit & Analytics", "利润报表与预测"],
  agent: ["Valuation Agent", "AI 收车顾问"],
  system: ["System", "系统设置"],
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

function today() {
  const value = new Date();
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}-${String(
    value.getDate()
  ).padStart(2, "0")}`;
}

function monthNow() {
  const value = new Date();
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}`;
}

function money(value) {
  return Number(value || 0).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function e(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function hasPermission(permission) {
  return state.permissions.has(permission);
}

function hasModule(module) {
  return state.modules.has(module);
}

async function api(path, options = {}) {
  const init = {
    ...options,
    signal: options.signal || state.requestController.signal,
    headers: { ...(options.headers || {}) },
  };
  if (init.body && typeof init.body !== "string" && !(init.body instanceof FormData)) {
    init.body = JSON.stringify(init.body);
    init.headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, init);
  const isJson = response.headers.get("content-type")?.includes("application/json");
  const data = isJson ? await response.json() : await response.text();
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/login") showLogin();
    const error = new Error(data.error || `请求失败（${response.status}）`);
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

async function run(action, successMessage = "") {
  try {
    const result = await action();
    if (successMessage) notify(successMessage, "success");
    return result;
  } catch (error) {
    if (error.name === "AbortError") return null;
    notify(error.message || "操作失败", "error");
    return null;
  }
}

async function runForm(event, action, successMessage = "") {
  event.preventDefault();
  const form = event.currentTarget;
  if (form.dataset.submitting === "true") return null;
  const submitters = [...form.querySelectorAll("button[type=submit], input[type=submit]")];
  form.dataset.submitting = "true";
  submitters.forEach((control) => {
    control.disabled = true;
  });
  try {
    return await run(() => action(event), successMessage);
  } finally {
    delete form.dataset.submitting;
    submitters.forEach((control) => {
      control.disabled = false;
    });
  }
}

function notify(message, type = "info") {
  const toast = $("#toast");
  toast.textContent = message;
  toast.className = `toast ${type}`;
  toast.classList.remove("hidden");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => toast.classList.add("hidden"), 3500);
}

function formData(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function setOptions(select, values, placeholder = "", preserve = true) {
  const current = preserve ? select.value : "";
  select.innerHTML = "";
  if (placeholder) select.append(new Option(placeholder, ""));
  values.forEach((value) => {
    const label = typeof value === "string" ? value : value.label;
    const optionValue = typeof value === "string" ? value : value.value;
    select.append(new Option(label, optionValue));
  });
  if ([...select.options].some((option) => option.value === current)) select.value = current;
}

function table(headers, rows, empty = "暂无数据") {
  if (!rows.length) return `<p class="empty">${e(empty)}</p>`;
  return `
    <div class="table-wrap">
      <table>
        <thead><tr>${headers.map((header) => `<th scope="col">${e(header.label)}</th>`).join("")}</tr></thead>
        <tbody>
          ${rows
            .map(
              (row) =>
                `<tr>${headers
                  .map((header) => {
                    const value = header.render ? header.render(row) : e(row[header.key]);
                    return `<td class="${e(header.className || "")}">${value}</td>`;
                  })
                  .join("")}</tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>`;
}

function clearSessionData() {
  state.requestController.abort();
  state.requestController = new AbortController();
  $$("form").forEach((form) => {
    form.reset();
    delete form.dataset.submitting;
    form.querySelectorAll("button[type=submit], input[type=submit], textarea").forEach((control) => {
      control.disabled = false;
    });
  });
  state.meta = { statuses: [], cost_types: [], price_segments: [], roles: {} };
  state.user = null;
  state.permissions = new Set();
  state.modules = new Set();
  state.allCars = [];
  state.carList = [];
  state.inventory = [];
  state.inventorySummary = {};
  state.costs = [];
  state.sales = [];
  state.users = [];
  state.agentConversations = [];
  state.agentConversationId = null;
  state.agentStatus = null;
  state.marketData = null;
  state.agentBusy = false;
  [
    "#workbench-kpis",
    "#workbench-inventory",
    "#kpi-grid",
    "#dashboard-profit-chart",
    "#slow-inventory",
    "#recent-sales",
    "#model-rankings",
    "#risk-rankings",
    "#car-list",
    "#inventory-kpis",
    "#inventory-list",
    "#event-list",
    "#cost-list",
    "#sale-list",
    "#profit-summary",
    "#monthly-chart",
    "#brand-profit-chart",
    "#brand-stats",
    "#segment-profit-chart",
    "#segment-stats",
    "#monthly-stats",
    "#model-stats",
    "#prediction-list",
    "#candidate-result",
    "#agent-conversation-list",
    "#agent-messages",
    "#agent-profile",
    "#market-summary",
    "#market-list",
    "#user-list",
    "#audit-list",
  ].forEach((selector) => {
    const element = $(selector);
    if (element) element.replaceChildren();
  });
  [
    ["#cost-form select[name=car_id]", "请选择车辆"],
    ["#cost-filter-car", "全部车辆"],
    ["#sale-form select[name=car_id]", "请选择待售车辆"],
  ].forEach(([selector, label]) => {
    const select = $(selector);
    if (select) select.replaceChildren(new Option(label, ""));
  });
  $("#session-user").textContent = "";
  $("#session-role").textContent = "";
  $("#cost-total").textContent = "";
  $("#sale-total-profit").textContent = "";
  $("#event-title").textContent = "车辆轨迹";
  $("#agent-conversation-title").textContent = "AI 收车顾问";
  $("#agent-provider-badge").textContent = "";
  $("#market-source-note").textContent = "正在读取市场样本……";
  $("#demo-data-warning").classList.add("hidden");
  $("#password-warning").classList.add("hidden");
  $$(".view").forEach((view) => view.classList.remove("active"));
  $$(".nav").forEach((button) => {
    button.classList.remove("active");
    button.removeAttribute("aria-current");
  });
  if ($("#account-dialog")?.open) $("#account-dialog").close();
}

function showLogin() {
  clearSessionData();
  document.title = "车管家";
  $("#login-screen").classList.remove("hidden");
  $("#app-shell").classList.add("hidden");
}

function showApp(user) {
  state.user = user;
  state.permissions = new Set(user.permissions || []);
  state.modules = new Set(user.modules || []);
  $("#login-screen").classList.add("hidden");
  $("#app-shell").classList.remove("hidden");
  $("#app-shell").dataset.role = user.role || "viewer";
  $("#session-user").textContent = user.username;
  $("#session-role").textContent = user.role_label || user.role;
  $("#topbar-role").textContent = user.role_label || user.role;
  const roleUi = ROLE_UI[user.role] || ROLE_UI.viewer;
  $("#workspace-name").textContent = roleUi.name;
  $("#workspace-description").textContent = roleUi.description;
  $("#password-warning").classList.toggle("hidden", !user.needs_password_change);
  applyPermissions();
}

function applyPermissions() {
  $$('[data-module]').forEach((element) => element.classList.toggle("hidden", !hasModule(element.dataset.module)));
  $$(".write-only").forEach((element) => element.classList.toggle("hidden", !hasPermission("write")));
  $$(".admin-only").forEach((element) => element.classList.toggle("hidden", !hasPermission("settings")));
  $("#export-actions").classList.toggle("hidden", !hasPermission("export"));
}

async function boot() {
  bindEvents();
  let authenticated = false;
  try {
    const session = await api("/api/session");
    authenticated = true;
    showApp(session);
    await loadMeta();
    await refreshAll();
  } catch (error) {
    if (!authenticated || error.status === 401) {
      showLogin();
    } else {
      notify(`部分模块加载失败：${error.message || "请稍后重试"}`, "error");
    }
  }
}

async function loadMeta() {
  state.meta = await api("/api/meta");
  showApp({ ...state.meta.user, permissions: state.meta.user.permissions });
  setOptions($("#car-form select[name=status]"), state.meta.statuses, "", false);
  setOptions(
    $("#inventory-form select[name=status]"),
    state.meta.statuses.filter((status) => status !== "已售出"),
    "",
    false
  );
  setOptions($("#car-filter-status"), state.meta.statuses, "全部状态", false);
  setOptions($("#car-filter-segment"), state.meta.price_segments, "全部价位段", false);
  setOptions(
    $("#inventory-filter-status"),
    state.meta.statuses.filter((status) => !["已售出"].includes(status)),
    "全部库存状态",
    false
  );
  setOptions($("#cost-form select[name=cost_type]"), state.meta.cost_types, "", false);
  setOptions($("#cost-filter-type"), state.meta.cost_types, "全部成本类型", false);
  $("#car-form input[name=purchase_date]").value = today();
  $("#cost-form input[name=cost_date]").value = today();
  $("#sale-form input[name=sale_date]").value = today();
  $("#sale-filter-month").value = monthNow();
  $("#stats-year").value = new Date().getFullYear();
}

async function refreshAll() {
  if (hasModule("cars") || hasModule("inventory") || hasModule("costs") || hasModule("sales")) {
    await loadAllCars();
  }
  const loaders = [];
  if (hasModule("dashboard")) loaders.push(renderDashboard());
  if (hasModule("cars")) loaders.push(loadCars());
  if (hasModule("inventory")) loaders.push(loadInventory());
  if (hasModule("costs")) loaders.push(loadCosts());
  if (hasModule("sales")) loaders.push(loadSales());
  if (hasModule("stats")) loaders.push(renderStats());
  if (hasModule("agent")) loaders.push(loadAgentWorkspace());
  if (hasModule("system")) loaders.push(loadSystem());
  await Promise.all(loaders);
  if (hasModule("workbench")) renderSalesWorkbench();
  switchView(state.user?.default_view || firstAllowedView());
}

function bindEvents() {
  $("#login-form").addEventListener("submit", (event) =>
    run(async () => {
      event.preventDefault();
      $("#login-error").textContent = "";
      try {
        const user = await api("/api/login", { method: "POST", body: formData(event.currentTarget) });
        showApp(user);
        await loadMeta();
        await refreshAll();
      } catch (error) {
        $("#login-error").textContent = error.message;
      }
    })
  );
  $("#logout-btn").addEventListener("click", () =>
    run(async () => {
      await api("/api/session", { method: "DELETE" });
      showLogin();
    })
  );
  $$(".nav").forEach((button) => button.addEventListener("click", () => switchView(button.dataset.view)));
  $$('[data-view-target]').forEach((button) =>
    button.addEventListener("click", () => switchView(button.dataset.viewTarget))
  );
  $("#account-button").addEventListener("click", openAccountDialog);
  $("#password-warning-action").addEventListener("click", openAccountDialog);
  $("#close-account-dialog").addEventListener("click", () => $("#account-dialog").close());

  $("#car-form").addEventListener("submit", (event) => runForm(event, saveCar, "车辆档案已保存"));
  $("#reset-car").addEventListener("click", resetCarForm);
  $("#refresh-cars").addEventListener("click", () => run(loadCars));
  $("#upload-file-btn").addEventListener("click", () => run(uploadCarFile, "文件已上传"));

  $("#inventory-form").addEventListener("submit", (event) => runForm(event, saveInventory, "库存调整已保存"));
  $("#reset-inventory").addEventListener("click", resetInventoryForm);
  $("#refresh-inventory").addEventListener("click", () => run(loadInventory));

  $("#cost-form").addEventListener("submit", (event) => runForm(event, saveCost, "成本记录已保存"));
  $("#reset-cost").addEventListener("click", resetCostForm);
  $("#refresh-costs").addEventListener("click", () => run(loadCosts));

  $("#sale-form").addEventListener("submit", (event) => runForm(event, saveSale, "销售记录已保存"));
  $("#reset-sale").addEventListener("click", resetSaleForm);
  $("#refresh-sales").addEventListener("click", () => run(loadSales));

  $("#refresh-stats").addEventListener("click", () => run(renderStats));
  $("#candidate-form").addEventListener("submit", (event) => runForm(event, evaluateCandidate));
  $("#new-agent-conversation").addEventListener("click", () => run(newAgentConversation));
  $("#agent-message-form").addEventListener("submit", (event) => run(() => sendAgentMessage(event)));
  $$(".agent-prompt").forEach((button) =>
    button.addEventListener("click", () => {
      $("#agent-message-form textarea[name=content]").value = button.textContent.trim();
      $("#agent-message-form textarea[name=content]").focus();
    })
  );

  $("#settings-form").addEventListener("submit", (event) => runForm(event, saveSettings, "系统参数已保存"));
  $("#password-form").addEventListener("submit", (event) => runForm(event, changePassword, "密码已修改"));
  $("#user-form").addEventListener("submit", (event) => runForm(event, createUser, "账号已创建"));

  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const id = Number(target.dataset.id || 0);
    const actions = {
      "edit-car": () => editCar(id),
      "delete-car": () => run(() => removeCar(id)),
      "manage-inventory": () => manageInventory(id),
      "show-events": () => run(() => showEvents(id)),
      "close-events": closeEvents,
      "edit-cost": () => editCost(id),
      "delete-cost": () => run(() => removeCost(id)),
      "edit-sale": () => editSale(id),
      "delete-sale": () => run(() => removeSale(id)),
      "delete-user": () => run(() => removeUser(id)),
      "open-agent-conversation": () => run(() => openAgentConversation(id)),
      "archive-agent-conversation": () => run(() => archiveAgentConversation(id)),
      "save-agent-draft": () => run(() => saveAgentDraft(id)),
      "open-profit-report": () => {
        switchView("stats");
        window.scrollTo({ top: 0, behavior: "smooth" });
      },
    };
    if (actions[target.dataset.action]) actions[target.dataset.action]();
  });
}

function switchView(view) {
  const titles = VIEW_CONFIG[view];
  const panel = document.getElementById(view);
  if (!titles || !panel || !hasModule(view)) return false;
  $$(".nav").forEach((button) => {
    const active = button.dataset.view === view;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  $$(".view").forEach((panel) => panel.classList.toggle("active", panel.id === view));
  $("#view-kicker").textContent = titles[0];
  $("#view-title").textContent = titles[1];
  document.title = `${titles[1]}｜车管家`;
  const activeNav = $(`.nav[data-view="${view}"]`);
  activeNav?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
  if (view === "agent") run(loadAgentWorkspace);
  return true;
}

function firstAllowedView() {
  return Object.keys(VIEW_CONFIG).find((view) => hasModule(view)) || "inventory";
}

function openAccountDialog() {
  const dialog = $("#account-dialog");
  if (!dialog.open) dialog.showModal();
  dialog.querySelector("input")?.focus();
}

async function loadAllCars() {
  const data = await api("/api/cars");
  state.allCars = data.items;
  renderCarSelectors();
}

function renderCarSelectors() {
  const options = state.allCars.map((car) => ({
    label: `${car.car_code}｜${car.brand} ${car.model}｜${car.status}`,
    value: String(car.id),
  }));
  setOptions($("#cost-form select[name=car_id]"), options, "请选择车辆");
  setOptions($("#cost-filter-car"), options, "全部车辆");
  const saleOptions = state.allCars
    .filter((car) => !car.sale_id && !["已退车", "已售出"].includes(car.status))
    .map((car) => ({
      label: `${car.car_code}｜${car.brand} ${car.model}｜${car.status}`,
      value: String(car.id),
    }));
  setOptions($("#sale-form select[name=car_id]"), saleOptions, "请选择待售车辆");
}

async function renderDashboard() {
  const data = await api("/api/dashboard");
  const demoWarning = $("#demo-data-warning");
  demoWarning.textContent = `当前经营指标包含 ${Number(data.simulation_case_count || 0)} 辆模拟车辆和 ${Number(
    data.simulation_sale_count || 0
  )} 笔模拟成交，不代表门店真实业绩。`;
  demoWarning.classList.toggle("hidden", !Number(data.simulation_case_count || 0));
  const bookMargin = Number(data.inventory_book_margin || 0);
  const kpis = [
    { label: "当前库存", value: data.current_inventory_count, meta: `${data.overdue_inventory_count} 辆需关注`, tone: "info" },
    { label: "库存购入成本", value: `¥${money(data.inventory_purchase_cost)}`, meta: "当前资金占用", tone: "neutral" },
    {
      label: "库存挂牌金额",
      value: `¥${money(data.inventory_listing_value)}`,
      meta: `扣除附加成本后价差 ¥${money(bookMargin)}`,
      tone: "neutral",
    },
    { label: "本月销量", value: data.month_sale_count, meta: `${data.month} 成交`, tone: "info" },
    { label: "本月销售额", value: `¥${money(data.month_sale_amount)}`, meta: "成交价累计", tone: "neutral" },
    {
      label: "本月净利润",
      value: `¥${money(data.month_net_profit)}`,
      meta: `单车均利 ¥${money(data.avg_profit)}`,
      tone: Number(data.month_net_profit) < 0 ? "negative" : "positive",
    },
    {
      label: "月库存周转率",
      value: `${Number(data.inventory_turnover_rate).toFixed(2)} 次`,
      meta: "销量 ÷ 平均库存",
      tone: "info",
    },
    {
      label: "库存预警 / 严重",
      value: `${data.overdue_inventory_count} / ${data.critical_inventory_count}`,
      meta: `${data.critical_inventory_count} 辆严重超期`,
      tone: data.critical_inventory_count ? "negative" : data.overdue_inventory_count ? "warning" : "positive",
    },
  ];
  $("#kpi-grid").innerHTML = kpis
    .map(
      (item) => `
        <article class="kpi ${e(item.tone)}">
          <span>${e(item.label)}</span>
          <strong>${e(item.value)}</strong>
          <small>${e(item.meta)}</small>
        </article>`
    )
    .join("");
  renderProfitTrendChart(data.year_monthly || [], $("#dashboard-profit-chart"), true);
  $("#slow-inventory").innerHTML = table(
    [
      { label: "车辆", render: (row) => `${e(row.brand)} ${e(row.model)}` },
      { label: "状态", render: (row) => statusBadge(row.status) },
      { label: "风险", render: (row) => riskBadge(row.risk_level, row.inventory_days) },
      { label: "当前售价", render: (row) => money(row.current_price) },
    ],
    data.slow_inventory
  );
  $("#recent-sales").innerHTML = table(
    [
      { label: "日期", key: "sale_date" },
      { label: "车辆", render: (row) => `${e(row.brand)} ${e(row.model)}` },
      { label: "成交价", render: (row) => money(row.sale_price) },
      { label: "净利润", render: (row) => profitText(row.net_profit) },
    ],
    data.recent_sales
  );
  $("#model-rankings").innerHTML =
    `<h4>热销车型</h4>` +
    table(
      [
        { label: "车型", key: "model" },
        { label: "近一年销量", key: "sale_count" },
      ],
      data.hot_models
    ) +
    `<h4>高利润车型</h4>` +
    table(
      [
        { label: "车型", key: "model" },
        { label: "平均利润", render: (row) => money(row.avg_profit) },
        { label: "样本", key: "sale_count" },
      ],
      data.high_profit_models
    );
  $("#risk-rankings").innerHTML =
    `<h4>低周转车型</h4>` +
    table(
      [
        { label: "车型", key: "model" },
        { label: "平均库存天数", key: "avg_inventory_days" },
        { label: "样本", key: "sale_count" },
      ],
      data.slow_models
    ) +
    `<h4>亏损成交</h4>` +
    table(
      [
        { label: "车辆", render: (row) => `${e(row.brand)} ${e(row.model)}` },
        { label: "日期", key: "sale_date" },
        { label: "净利润", render: (row) => profitText(row.net_profit) },
      ],
      data.loss_sales
    );
}

function carFilterParams() {
  const params = new URLSearchParams();
  const values = {
    brand: $("#car-filter-brand").value,
    model: $("#car-filter-model").value,
    status: $("#car-filter-status").value,
    price_segment: $("#car-filter-segment").value,
  };
  Object.entries(values).forEach(([key, value]) => value && params.set(key, value));
  if ($("#car-filter-overdue").checked) params.set("overdue", "1");
  return params;
}

async function loadCars() {
  const data = await api(`/api/cars?${carFilterParams().toString()}`);
  state.carList = data.items;
  const actions = (row) => {
    const buttons = [];
    if (hasPermission("write")) buttons.push(actionButton("编辑", "edit-car", row.id));
    if (hasPermission("delete")) buttons.push(actionButton("删除", "delete-car", row.id));
    return buttons.join("");
  };
  const columns = [
      { label: "编号", key: "car_code" },
      { label: "车辆", render: (row) => `${e(row.brand)} ${e(row.model)} ${e(row.year_version || "")}` },
      { label: "价位段", key: "price_segment" },
      { label: "状态", render: (row) => statusBadge(row.status) },
      { label: "购入价", render: (row) => money(row.purchase_price) },
      { label: "当前售价", render: (row) => money(row.current_price) },
      { label: "库存天数", key: "inventory_days" },
      { label: "附件", render: (row) => attachmentLink(row.photo_url) },
      { label: "操作", className: "actions", render: actions },
  ];
  if (state.user?.role === "admin") {
    columns.splice(6, 0, { label: "累计成本", render: (row) => money(row.total_cost) });
  }
  $("#car-list").innerHTML = table(columns, state.carList);
}

async function saveCar(event) {
  event.preventDefault();
  const data = formData(event.currentTarget);
  const id = data.id;
  delete data.id;
  if (id) await api(`/api/cars/${id}`, { method: "PUT", body: data });
  else await api("/api/cars", { method: "POST", body: data });
  resetCarForm();
  await refreshBusinessViews();
}

async function uploadCarFile() {
  const input = $("#car-file");
  const file = input.files[0];
  if (!file) throw new Error("请先选择 JPG、PNG、WebP 或 PDF 文件");
  const body = new FormData();
  body.append("file", file);
  const result = await api("/api/uploads", { method: "POST", body });
  $("#car-form input[name=photo_url]").value = result.url;
  input.value = "";
}

function editCar(id) {
  const car = state.allCars.find((item) => item.id === id);
  if (!car) return;
  const form = $("#car-form");
  Object.entries(car).forEach(([key, value]) => {
    if (!form.elements[key]) return;
    if (form.elements[key].type === "checkbox") form.elements[key].checked = Boolean(value);
    else form.elements[key].value = value ?? "";
  });
  switchView("cars");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function removeCar(id) {
  if (!confirm("确认删除该车辆？")) return;
  try {
    await api(`/api/cars/${id}`, { method: "DELETE" });
  } catch (error) {
    if (error.status !== 409 || !confirm(`${error.message}\n\n是否继续删除关联数据？`)) throw error;
    await api(`/api/cars/${id}?force=1`, { method: "DELETE" });
  }
  notify("车辆及确认的关联数据已删除", "success");
  await refreshBusinessViews();
}

function resetCarForm() {
  $("#car-form").reset();
  $("#car-form input[name=id]").value = "";
  $("#car-form input[name=purchase_date]").value = today();
  $("#car-form select[name=status]").value = "整备中";
}

function inventoryFilterParams() {
  const params = new URLSearchParams();
  const values = {
    brand: $("#inventory-filter-brand").value,
    model: $("#inventory-filter-model").value,
    status: $("#inventory-filter-status").value,
    risk: $("#inventory-filter-risk").value,
  };
  Object.entries(values).forEach(([key, value]) => value && params.set(key, value));
  return params;
}

async function loadInventory() {
  const data = await api(`/api/inventory?${inventoryFilterParams().toString()}`);
  state.inventory = data.items;
  state.inventorySummary = data.summary;
  const summary = data.summary;
  const operationalKpis = [
    ["可管理库存", summary.inventory_count],
    ["预警车辆", summary.warning_count],
    ["严重超期", summary.critical_count],
  ];
  const financialKpis = [
    ["库存购入成本", `¥${money(summary.purchase_cost)}`],
    ["挂牌金额", `¥${money(summary.listing_value)}`],
    ["账面毛利空间", `¥${money(summary.book_margin)}`],
  ];
  const kpis = state.user?.role === "admin"
    ? [operationalKpis[0], ...financialKpis, ...operationalKpis.slice(1)]
    : operationalKpis;
  $("#inventory-kpis").innerHTML = kpis
    .map(([label, value]) => `<article class="kpi"><span>${e(label)}</span><strong>${e(value)}</strong></article>`)
    .join("");
  $("#inventory-list").innerHTML = table(
    [
      { label: "车辆", render: (row) => `${e(row.car_code)}｜${e(row.brand)} ${e(row.model)}` },
      { label: "状态", render: (row) => statusBadge(row.status) },
      { label: "价位段", key: "price_segment" },
      { label: "当前售价", render: (row) => money(row.current_price) },
      { label: "库存天数", key: "inventory_days" },
      { label: "风险", render: (row) => riskBadge(row.risk_level, row.inventory_days) },
      {
        label: "操作",
        className: "actions",
        render: (row) =>
          `${hasPermission("write") ? actionButton("调整", "manage-inventory", row.id) : ""}${actionButton("轨迹", "show-events", row.id)}`,
      },
    ],
    state.inventory
  );
}

function renderSalesWorkbench() {
  const summary = state.inventorySummary || {};
  const reserved = state.inventory.filter((car) => car.status === "已预订").length;
  const recentThreshold = new Date();
  recentThreshold.setDate(recentThreshold.getDate() - 30);
  const recent = state.inventory.filter((car) => {
    const purchaseDate = car.purchase_date ? new Date(`${car.purchase_date}T00:00:00`) : null;
    return purchaseDate && purchaseDate >= recentThreshold;
  }).length;
  const kpis = [
    { label: "当前库存", value: summary.inventory_count || 0, meta: "可跟进车辆", tone: "info" },
    { label: "库存预警", value: summary.warning_count || 0, meta: "建议今日联系", tone: summary.warning_count ? "warning" : "positive" },
    { label: "严重超期", value: summary.critical_count || 0, meta: "优先处理", tone: summary.critical_count ? "negative" : "positive" },
    { label: "近 30 天入库", value: recent, meta: `${reserved} 辆已预订`, tone: "neutral" },
  ];
  $("#workbench-kpis").innerHTML = kpis
    .map(
      (item) => `<article class="kpi ${e(item.tone)}"><span>${e(item.label)}</span><strong>${e(item.value)}</strong><small>${e(item.meta)}</small></article>`
    )
    .join("");
  const priority = [...state.inventory]
    .sort((a, b) => {
      const rank = { critical: 2, warning: 1, normal: 0 };
      return (rank[b.risk_level] - rank[a.risk_level]) || (b.inventory_days - a.inventory_days);
    })
    .slice(0, 6);
  $("#workbench-inventory").innerHTML = table(
    [
      { label: "车辆", render: (row) => `${e(row.car_code)}｜${e(row.brand)} ${e(row.model)}` },
      { label: "状态", render: (row) => statusBadge(row.status) },
      { label: "库存", render: (row) => riskBadge(row.risk_level, row.inventory_days) },
      { label: "操作", className: "actions", render: (row) => actionButton("跟进", "manage-inventory", row.id) },
    ],
    priority,
    "暂无需要跟进的库存车辆"
  );
}

function manageInventory(id) {
  const car = state.allCars.find((item) => item.id === id);
  if (!car) return;
  const form = $("#inventory-form");
  form.elements.car_id.value = car.id;
  form.elements.car_label.value = `${car.car_code}｜${car.brand} ${car.model}`;
  form.elements.status.value = car.status;
  form.elements.current_price.value = car.current_price;
  form.elements.remark.value = "";
  switchView("inventory");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function saveInventory(event) {
  event.preventDefault();
  const data = formData(event.currentTarget);
  const carId = data.car_id;
  if (!carId) throw new Error("请先从库存列表选择车辆");
  delete data.car_id;
  delete data.car_label;
  await api(`/api/inventory/${carId}`, { method: "PUT", body: data });
  resetInventoryForm();
  await refreshBusinessViews();
}

function resetInventoryForm() {
  $("#inventory-form").reset();
  $("#inventory-form input[name=car_id]").value = "";
}

async function showEvents(id) {
  const car = state.allCars.find((item) => item.id === id);
  const data = await api(`/api/cars/${id}/events`);
  $("#event-title").textContent = `${car ? `${car.brand} ${car.model}` : "车辆"}轨迹`;
  $("#event-list").innerHTML = table(
    [
      { label: "日期", key: "event_date" },
      { label: "事件", key: "event_type" },
      { label: "原值", key: "old_value" },
      { label: "新值", key: "new_value" },
      { label: "操作人", key: "operator" },
      { label: "说明", key: "remark" },
    ],
    data.items
  );
  $("#event-panel").classList.remove("hidden");
}

function closeEvents() {
  $("#event-panel").classList.add("hidden");
}

function costFilterParams() {
  const params = new URLSearchParams();
  const values = {
    car_id: $("#cost-filter-car").value,
    cost_type: $("#cost-filter-type").value,
    date_from: $("#cost-filter-from").value,
    date_to: $("#cost-filter-to").value,
  };
  Object.entries(values).forEach(([key, value]) => value && params.set(key, value));
  return params;
}

async function loadCosts() {
  const data = await api(`/api/costs?${costFilterParams().toString()}`);
  state.costs = data.items;
  $("#cost-total").textContent = `筛选合计：¥${money(data.total_amount)}`;
  $("#cost-list").innerHTML = table(
    [
      { label: "车辆", render: (row) => `${e(row.car_code)}｜${e(row.brand)} ${e(row.model)}` },
      { label: "类型", key: "cost_type" },
      { label: "金额", render: (row) => money(row.cost_amount) },
      { label: "日期", key: "cost_date" },
      { label: "备注", key: "remark" },
      {
        label: "操作",
        className: "actions",
        render: (row) =>
          `${hasPermission("write") ? actionButton("编辑", "edit-cost", row.id) : ""}${
            hasPermission("delete") ? actionButton("删除", "delete-cost", row.id) : ""
          }`,
      },
    ],
    state.costs
  );
}

async function saveCost(event) {
  event.preventDefault();
  const data = formData(event.currentTarget);
  const id = data.id;
  const carId = data.car_id;
  delete data.id;
  delete data.car_id;
  if (id) await api(`/api/costs/${id}`, { method: "PUT", body: data });
  else await api(`/api/cars/${carId}/costs`, { method: "POST", body: data });
  resetCostForm();
  await refreshBusinessViews();
}

function editCost(id) {
  const cost = state.costs.find((item) => item.id === id);
  if (!cost) return;
  const form = $("#cost-form");
  Object.entries(cost).forEach(([key, value]) => {
    if (form.elements[key]) form.elements[key].value = value ?? "";
  });
  form.elements.id.value = cost.id;
  form.elements.car_id.value = cost.car_id;
  switchView("costs");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function removeCost(id) {
  if (!confirm("确认删除该成本记录？")) return;
  await api(`/api/costs/${id}`, { method: "DELETE" });
  notify("成本记录已删除", "success");
  await refreshBusinessViews();
}

function resetCostForm() {
  $("#cost-form").reset();
  $("#cost-form input[name=id]").value = "";
  $("#cost-form input[name=cost_date]").value = today();
}

function saleFilterParams() {
  const params = new URLSearchParams();
  const values = {
    month: $("#sale-filter-month").value,
    brand: $("#sale-filter-brand").value,
    model: $("#sale-filter-model").value,
    channel: $("#sale-filter-channel").value,
    salesperson: $("#sale-filter-person").value,
    min_profit: $("#sale-filter-min-profit").value,
    max_profit: $("#sale-filter-max-profit").value,
  };
  Object.entries(values).forEach(([key, value]) => value && params.set(key, value));
  return params;
}

async function loadSales() {
  const data = await api(`/api/sales?${saleFilterParams().toString()}`);
  state.sales = data.items;
  $("#sale-total-profit").textContent = `筛选净利润：¥${money(data.total_profit)}`;
  $("#sale-list").innerHTML = table(
    [
      { label: "日期", key: "sale_date" },
      { label: "车辆", render: (row) => `${e(row.car_code)}｜${e(row.brand)} ${e(row.model)}` },
      { label: "成交价", render: (row) => money(row.sale_price) },
      { label: "额外成本", render: (row) => money(Number(row.total_cost) + Number(row.transfer_fee)) },
      { label: "净利润", render: (row) => profitText(row.net_profit) },
      { label: "利润率", render: (row) => `${(Number(row.profit_rate || 0) * 100).toFixed(2)}%` },
      { label: "库存天数", key: "inventory_days" },
      { label: "渠道", key: "sale_channel" },
      { label: "客户电话", render: (row) => e(maskPhone(row.customer_phone)) },
      {
        label: "操作",
        className: "actions",
        render: (row) =>
          `${hasPermission("write") ? actionButton("编辑", "edit-sale", row.id) : ""}${
            hasPermission("delete") ? actionButton("删除", "delete-sale", row.id) : ""
          }`,
      },
    ],
    state.sales
  );
}

async function saveSale(event) {
  event.preventDefault();
  const data = formData(event.currentTarget);
  const id = data.id;
  delete data.id;
  if (id) {
    delete data.car_id;
    await api(`/api/sales/${id}`, { method: "PUT", body: data });
  } else {
    await api("/api/sales", { method: "POST", body: data });
  }
  resetSaleForm();
  await refreshBusinessViews();
}

function editSale(id) {
  const sale = state.sales.find((item) => item.id === id);
  if (!sale) return;
  const form = $("#sale-form");
  if (![...form.elements.car_id.options].some((option) => option.value === String(sale.car_id))) {
    form.elements.car_id.append(new Option(`${sale.car_code}｜${sale.brand} ${sale.model}｜已售出`, sale.car_id));
  }
  Object.entries(sale).forEach(([key, value]) => {
    if (form.elements[key]) form.elements[key].value = value ?? "";
  });
  form.elements.id.value = sale.id;
  form.elements.car_id.value = sale.car_id;
  switchView("sales");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function removeSale(id) {
  if (!confirm("确认删除销售记录？车辆会恢复为“在售”。")) return;
  await api(`/api/sales/${id}`, { method: "DELETE" });
  notify("销售记录已删除，车辆已恢复在售", "success");
  await refreshBusinessViews();
}

function resetSaleForm() {
  $("#sale-form").reset();
  $("#sale-form input[name=id]").value = "";
  $("#sale-form input[name=sale_date]").value = today();
  renderCarSelectors();
}

async function renderStats() {
  const year = $("#stats-year").value || new Date().getFullYear();
  const model = encodeURIComponent($("#stats-model").value || "");
  const [monthly, modelStats, segments, brands, predictions] = await Promise.all([
    api(`/api/stats/monthly?year=${year}`),
    api(`/api/stats/model?model=${model}`),
    api("/api/stats/segments"),
    api("/api/stats/brands"),
    api("/api/predictions/cars"),
  ]);
  renderProfitSummary(monthly.items);
  renderProfitTrendChart(monthly.items, $("#monthly-chart"));
  renderProfitRankingChart(brands.items, "brand", $("#brand-profit-chart"), "暂无品牌利润数据");
  renderProfitRankingChart(segments.items, "price_segment", $("#segment-profit-chart"), "暂无价位段利润数据");
  $("#monthly-stats").innerHTML = table(
    [
      { label: "月份", key: "month" },
      { label: "销量", key: "sale_count" },
      { label: "购入", key: "purchase_count" },
      { label: "销售额", render: (row) => money(row.total_sale_amount) },
      { label: "净利润", render: (row) => profitText(row.total_profit) },
      { label: "均库存量", key: "avg_inventory_count" },
      { label: "周转率", render: (row) => `${Number(row.inventory_turnover_rate).toFixed(2)} 次` },
      { label: "均库存天数", key: "avg_inventory_days" },
    ],
    monthly.items
  );
  $("#model-stats").innerHTML = table(
    [
      { label: "年份", key: "year" },
      { label: "销量", key: "sale_count" },
      { label: "均购入价", render: (row) => money(row.avg_purchase_price) },
      { label: "均成交价", render: (row) => money(row.avg_sale_price) },
      { label: "均净利润", render: (row) => profitText(row.avg_profit) },
      { label: "均库存天数", key: "avg_inventory_days" },
    ],
    modelStats.items,
    "输入车型后查看历史销售"
  );
  $("#segment-stats").innerHTML = table(
    [
      { label: "价位段", key: "price_segment" },
      { label: "库存", key: "current_stock" },
      { label: "销量", key: "sale_count" },
      { label: "总利润", render: (row) => profitText(row.total_profit) },
      { label: "均利", render: (row) => profitText(row.avg_profit) },
      { label: "均库存天数", key: "avg_inventory_days" },
      { label: "预测销量", key: "forecast_next_month_sales" },
      { label: "建议补货", key: "suggested_restock" },
      { label: "建议", key: "advice" },
    ],
    segments.items
  );
  $("#brand-stats").innerHTML = table(
    [
      { label: "品牌", key: "brand" },
      { label: "销量", key: "sale_count" },
      { label: "总利润", render: (row) => profitText(row.total_profit) },
      { label: "均利", render: (row) => profitText(row.avg_profit) },
      { label: "均库存天数", key: "avg_inventory_days" },
    ],
    brands.items
  );
  $("#prediction-list").innerHTML = table(
    [
      { label: "车辆", render: (row) => `${e(row.car_code)}｜${e(row.brand)} ${e(row.model)}` },
      { label: "综合分", render: (row) => scoreBadge(row.score) },
      { label: "30天售出概率", render: (row) => `${Number(row.probability_percent).toFixed(1)}%` },
      { label: "预计库存天数", key: "expected_inventory_days" },
      { label: "预计净利润", render: (row) => profitText(row.estimated_profit) },
      { label: "资金占用成本", render: (row) => money(row.estimated_capital_cost) },
      { label: "置信度", key: "confidence" },
      { label: "主要依据", render: (row) => e(row.reasons.join("；")) },
    ],
    predictions.items
  );
}

function renderProfitSummary(items) {
  const totalProfit = items.reduce((sum, item) => sum + Number(item.total_profit || 0), 0);
  const totalSales = items.reduce((sum, item) => sum + Number(item.total_sale_amount || 0), 0);
  const saleCount = items.reduce((sum, item) => sum + Number(item.sale_count || 0), 0);
  const activeMonths = items.filter(
    (item) => Number(item.sale_count || 0) > 0 || Number(item.total_profit || 0) !== 0
  );
  const bestMonth = activeMonths.length
    ? activeMonths.reduce((best, item) =>
        Number(item.total_profit || 0) > Number(best.total_profit || 0) ? item : best
      )
    : null;
  const profitMargin = totalSales ? (totalProfit / totalSales) * 100 : 0;
  const lossMonths = activeMonths.filter((item) => Number(item.total_profit || 0) < 0).length;
  const cards = [
    {
      label: "年度净利润",
      value: `¥${money(totalProfit)}`,
      meta: `${saleCount} 辆成交`,
      tone: totalProfit < 0 ? "negative" : "positive",
    },
    {
      label: "销售利润率",
      value: `${profitMargin.toFixed(2)}%`,
      meta: "净利润 ÷ 销售额",
      tone: profitMargin < 0 ? "negative" : "info",
    },
    {
      label: "最佳月份",
      value: bestMonth ? `${bestMonth.month.slice(5)} 月` : "--",
      meta: bestMonth ? `净利润 ¥${money(bestMonth.total_profit)}` : "暂无成交数据",
      tone: "info",
    },
    {
      label: "亏损月份",
      value: lossMonths,
      meta: activeMonths.length ? `共 ${activeMonths.length} 个经营月份` : "暂无成交数据",
      tone: lossMonths ? "negative" : "positive",
    },
  ];
  $("#profit-summary").innerHTML = cards
    .map(
      (item) => `
        <article class="kpi ${e(item.tone)}">
          <span>${e(item.label)}</span>
          <strong>${e(item.value)}</strong>
          <small>${e(item.meta)}</small>
        </article>`
    )
    .join("");
}

function renderProfitTrendChart(items, target, compact = false) {
  const data = items.map((item) => ({
    month: String(item.month || ""),
    profit: Number(item.total_profit || 0),
    sales: Number(item.sale_count || 0),
  }));
  const hasData = data.some((item) => item.profit !== 0 || item.sales !== 0);
  if (!hasData) {
    target.innerHTML = chartEmpty("暂无利润趋势", "录入销售记录后，图表会按月展示净利润与销量。");
    return;
  }

  const width = 960;
  const height = compact ? 250 : 340;
  const margin = { top: 24, right: 56, bottom: 46, left: 72 };
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const profits = data.map((item) => item.profit);
  const rawMin = Math.min(0, ...profits);
  const rawMax = Math.max(0, ...profits);
  const spread = Math.max(1, rawMax - rawMin);
  const minProfit = rawMin < 0 ? rawMin - spread * 0.08 : 0;
  const maxProfit = rawMax > 0 ? rawMax + spread * 0.08 : 0;
  const safeMax = maxProfit === minProfit ? minProfit + 1 : maxProfit;
  const yProfit = (value) =>
    margin.top + ((safeMax - value) / (safeMax - minProfit)) * plotHeight;
  const zeroY = yProfit(0);
  const maxSales = Math.max(1, ...data.map((item) => item.sales));
  const ySales = (value) => margin.top + plotHeight - (value / maxSales) * plotHeight;
  const step = plotWidth / data.length;
  const barWidth = Math.min(42, step * 0.52);
  const chartId = `${target.id}-title`;

  const grid = Array.from({ length: 5 }, (_, index) => {
    const ratio = index / 4;
    const y = margin.top + ratio * plotHeight;
    const value = safeMax - ratio * (safeMax - minProfit);
    return `
      <line class="chart-grid-line" x1="${margin.left}" y1="${y}" x2="${width - margin.right}" y2="${y}"></line>
      <text class="chart-axis-label" x="${margin.left - 10}" y="${y + 4}" text-anchor="end">${e(compactMoney(value))}</text>`;
  }).join("");

  const bars = data
    .map((item, index) => {
      const x = margin.left + index * step + (step - barWidth) / 2;
      const valueY = yProfit(item.profit);
      const y = Math.min(valueY, zeroY);
      const barHeight = item.profit === 0 ? 0 : Math.max(2, Math.abs(zeroY - valueY));
      const tone = item.profit < 0 ? "negative" : "positive";
      return `
        <g class="chart-column">
          <rect class="chart-bar ${tone}" x="${x}" y="${y}" width="${barWidth}" height="${barHeight}" rx="3">
            <title>${e(item.month)}：净利润 ¥${e(money(item.profit))}，销量 ${e(item.sales)} 辆</title>
          </rect>
          <text class="chart-month-label" x="${x + barWidth / 2}" y="${height - 18}" text-anchor="middle">${e(
            item.month.slice(5)
          )}月</text>
        </g>`;
    })
    .join("");

  const linePoints = data
    .map((item, index) => `${margin.left + index * step + step / 2},${ySales(item.sales)}`)
    .join(" ");
  const salePoints = data
    .map((item, index) => {
      const x = margin.left + index * step + step / 2;
      const y = ySales(item.sales);
      return `<circle class="chart-sale-point" cx="${x}" cy="${y}" r="4"><title>${e(item.month)}：销量 ${e(
        item.sales
      )} 辆</title></circle>`;
    })
    .join("");

  target.innerHTML = `
    <svg class="profit-chart" viewBox="0 0 ${width} ${height}" role="img" aria-labelledby="${e(chartId)}">
      <title id="${e(chartId)}">月度净利润柱形图与销量折线图</title>
      <desc>绿色柱表示正利润，红色柱表示亏损，蓝色折线表示月销量。</desc>
      ${grid}
      <line class="chart-zero-line" x1="${margin.left}" y1="${zeroY}" x2="${width - margin.right}" y2="${zeroY}"></line>
      ${bars}
      <polyline class="chart-sales-line" points="${linePoints}"></polyline>
      ${salePoints}
      <text class="chart-axis-title" x="${width - margin.right}" y="${margin.top - 8}" text-anchor="end">销量最高 ${e(
        maxSales
      )} 辆</text>
    </svg>`;
}

function renderProfitRankingChart(items, labelKey, target, emptyText) {
  const data = items
    .filter((item) => Number(item.sale_count || 0) > 0 || Number(item.total_profit || 0) !== 0)
    .sort((a, b) => Math.abs(Number(b.total_profit || 0)) - Math.abs(Number(a.total_profit || 0)))
    .slice(0, 6)
    .map((item) => ({
      label: String(item[labelKey] || "未分类"),
      value: Number(item.total_profit || 0),
      sales: Number(item.sale_count || 0),
    }));
  if (!data.length) {
    target.innerHTML = chartEmpty(emptyText, "产生对应成交记录后，这里会按利润贡献排序。");
    return;
  }

  const width = 680;
  const rowHeight = 48;
  const height = data.length * rowHeight + 28;
  const left = 112;
  const right = 116;
  const plotWidth = width - left - right;
  const values = data.map((item) => item.value);
  const minValue = Math.min(0, ...values);
  const maxValue = Math.max(0, ...values);
  const range = Math.max(1, maxValue - minValue);
  const x = (value) => left + ((value - minValue) / range) * plotWidth;
  const zeroX = x(0);

  const rows = data
    .map((item, index) => {
      const centerY = 22 + index * rowHeight;
      const valueX = x(item.value);
      const barX = Math.min(zeroX, valueX);
      const barWidth = Math.max(3, Math.abs(valueX - zeroX));
      const tone = item.value < 0 ? "negative" : "positive";
      return `
        <g>
          <text class="ranking-label" x="${left - 12}" y="${centerY + 4}" text-anchor="end">${e(
            shorten(item.label, 9)
          )}</text>
          <line class="ranking-track" x1="${left}" y1="${centerY}" x2="${width - right}" y2="${centerY}"></line>
          <rect class="ranking-bar ${tone}" x="${barX}" y="${centerY - 8}" width="${barWidth}" height="16" rx="3">
            <title>${e(item.label)}：总利润 ¥${e(money(item.value))}，销量 ${e(item.sales)} 辆</title>
          </rect>
          <text class="ranking-value ${tone}" x="${width - 8}" y="${centerY + 4}" text-anchor="end">${e(
            compactMoney(item.value)
          )}</text>
        </g>`;
    })
    .join("");

  target.innerHTML = `
    <svg class="profit-ranking-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="利润贡献排行">
      <line class="ranking-zero-line" x1="${zeroX}" y1="8" x2="${zeroX}" y2="${height - 14}"></line>
      ${rows}
    </svg>`;
}

function chartEmpty(title, detail) {
  return `
    <div class="chart-empty">
      <span class="chart-empty-mark" aria-hidden="true"></span>
      <div><strong>${e(title)}</strong><p>${e(detail)}</p></div>
    </div>`;
}

function compactMoney(value) {
  const number = Number(value || 0);
  const sign = number < 0 ? "-" : "";
  const absolute = Math.abs(number);
  if (absolute >= 100000000) return `${sign}¥${(absolute / 100000000).toFixed(1)}亿`;
  if (absolute >= 10000) return `${sign}¥${(absolute / 10000).toFixed(1)}万`;
  return `${sign}¥${Math.round(absolute)}`;
}

function shorten(value, maxLength) {
  const text = String(value || "");
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text;
}

async function evaluateCandidate(event) {
  event.preventDefault();
  const result = await api("/api/predictions/candidate", { method: "POST", body: formData(event.currentTarget) });
  $("#candidate-result").innerHTML = `
    <div class="score-card">
      <strong>${e(result.score)} 分</strong>
      <span>${e(result.brand)} ${e(result.model)}｜${e(result.price_segment)}</span>
    </div>
    <dl class="metrics">
      <div><dt>30天售出概率</dt><dd>${e(result.probability_percent)}%</dd></div>
      <div><dt>预计库存天数</dt><dd>${e(result.expected_inventory_days)} 天</dd></div>
      <div><dt>预计净利润</dt><dd>¥${money(result.estimated_profit)}</dd></div>
      <div><dt>预计资金成本</dt><dd>¥${money(result.estimated_capital_cost)}</dd></div>
      <div><dt>风险调整价值</dt><dd>¥${money(result.expected_value)}</dd></div>
      <div><dt>样本置信度</dt><dd>${e(result.confidence)}（${e(result.sample_size)} 条）</dd></div>
    </dl>
    <p class="muted">${e(result.reasons.join("；"))}</p>`;
}

async function loadAgentWorkspace() {
  const [status, conversations, marketData] = await Promise.all([
    api("/api/agent/status"),
    api("/api/agent/conversations"),
    api("/api/market/listings?limit=100"),
  ]);
  state.agentStatus = status;
  state.agentConversations = conversations.items;
  state.marketData = marketData;
  $("#agent-provider-badge").textContent =
    status.provider === "openai" ? `模型增强｜${status.model}` : "本地规则 Agent";
  $("#agent-provider-badge").className = `badge ${status.provider === "openai" ? "ok" : "neutral"}`;
  renderMarketData(marketData);
  renderAgentConversationList();
  const currentExists = state.agentConversations.some(
    (item) => item.id === Number(state.agentConversationId)
  );
  if (currentExists) {
    await openAgentConversation(state.agentConversationId, false);
  } else if (state.agentConversations.length) {
    await openAgentConversation(state.agentConversations[0].id, false);
  } else {
    state.agentConversationId = null;
    $("#agent-conversation-title").textContent = "AI 收车顾问";
    $("#agent-messages").innerHTML = hasPermission("write")
      ? `<div class="agent-empty">
          <strong>从一辆候选车开始</strong>
          <p>新建会话后输入年款、车型、里程、地区和车况。</p>
        </div>`
      : `<div class="agent-empty">
          <strong>暂无可查看的估价会话</strong>
          <p>只读账号可以查看已有会话，不能新建估价。</p>
        </div>`;
    renderAgentProfile({});
  }
}

function renderMarketData(data) {
  const summary = data?.summary || {};
  const items = data?.items || [];
  const sources = (summary.sources || [])
    .map((source) => `<span class="badge neutral">${e(source.name)} ${e(source.count)} 条</span>`)
    .join("");
  $("#market-source-note").innerHTML = sources
    ? `数据构成：<span class="market-source-badges">${sources}</span>`
    : "尚未导入外部市场样本";
  $("#market-summary").innerHTML = [
    ["样本总量", `${Number(summary.count || 0).toLocaleString("zh-CN")} 条`, "外部快照"],
    ["具名公开记录", `${Number(summary.named_count || 0).toLocaleString("zh-CN")} 条`, "可按品牌车型检索"],
    ["脱敏历史记录", `${Number(summary.anonymized_count || 0).toLocaleString("zh-CN")} 条`, "保留原始编码"],
    ["样本均价", `¥${money(summary.average_price)}`, `范围 ¥${money(summary.minimum_price)} - ¥${money(summary.maximum_price)}`],
  ]
    .map(
      ([label, value, note]) => `
        <div class="market-metric">
          <span>${e(label)}</span>
          <strong>${e(value)}</strong>
          <small>${e(note)}</small>
        </div>`
    )
    .join("");
  $("#market-list").innerHTML = table(
    [
      {
        label: "来源",
        render: (row) => `<strong>${e(row.source_name)}</strong><br><small class="muted">${
          row.source_type === "external_transaction" ? "成交记录" : "挂牌记录"
        }</small>`,
      },
      {
        label: "车辆",
        render: (row) => `<strong>${e(row.brand)} ${e(row.model)}</strong>${
          row.trim ? `<br><small class="muted">${e(row.trim)}</small>` : ""
        }`,
      },
      { label: "年份", render: (row) => e(row.license_year || row.registration_date || "-") },
      {
        label: "里程",
        render: (row) =>
          row.mileage_km == null ? "-" : `${Number(row.mileage_km).toLocaleString("zh-CN")} km`,
      },
      { label: "地区", render: (row) => e(row.city || "-") },
      { label: "参考价", render: (row) => `<strong>¥${money(row.price)}</strong>` },
      { label: "记录日期", render: (row) => e((row.observed_at || row.published_date || "-").slice(0, 10)) },
      { label: "售出用时", render: (row) => (row.days_to_sell == null ? "-" : `${e(row.days_to_sell)} 天`) },
      { label: "原始来源", render: (row) => attachmentLink(row.source_url) },
    ],
    items,
    "暂无外部市场样本"
  );
}

async function newAgentConversation() {
  const conversation = await api("/api/agent/conversations", { method: "POST", body: {} });
  state.agentConversationId = conversation.id;
  await loadAgentWorkspace();
  $("#agent-message-form textarea[name=content]").focus();
}

async function openAgentConversation(id, refreshList = true) {
  const conversation = await api(`/api/agent/conversations/${id}`);
  state.agentConversationId = conversation.id;
  $("#agent-conversation-title").textContent = conversation.title;
  renderAgentMessages(conversation.messages);
  renderAgentProfile(conversation.vehicle_profile || {});
  if (refreshList) {
    const list = await api("/api/agent/conversations");
    state.agentConversations = list.items;
    renderAgentConversationList();
  } else {
    renderAgentConversationList();
  }
}

function renderAgentConversationList() {
  const target = $("#agent-conversation-list");
  if (!state.agentConversations.length) {
    target.innerHTML = `<p class="empty">还没有估价会话</p>`;
    return;
  }
  target.innerHTML = state.agentConversations
    .map(
      (item) => `
        <article class="agent-conversation-item ${
          Number(item.id) === Number(state.agentConversationId) ? "active" : ""
        }">
          <button type="button" class="agent-conversation-open" data-action="open-agent-conversation" data-id="${Number(
            item.id
          )}">
            <strong>${e(item.title)}</strong>
            <small>${e(shorten(item.last_message || "尚无消息", 34))}</small>
          </button>
          ${
            hasPermission("write")
              ? `<button type="button" class="agent-archive" title="归档会话" aria-label="归档会话" data-action="archive-agent-conversation" data-id="${Number(
                  item.id
                )}">×</button>`
              : ""
          }
        </article>`
    )
    .join("");
}

async function archiveAgentConversation(id) {
  if (!confirm("确认归档该估价会话？历史估价数据仍会保留。")) return;
  await api(`/api/agent/conversations/${id}`, { method: "DELETE" });
  if (Number(state.agentConversationId) === Number(id)) state.agentConversationId = null;
  await loadAgentWorkspace();
}

async function sendAgentMessage(event) {
  event.preventDefault();
  if (state.agentBusy) return;
  const form = event.currentTarget;
  const content = form.elements.content.value.trim();
  if (!content) return;
  if (!state.agentConversationId) {
    const conversation = await api("/api/agent/conversations", { method: "POST", body: {} });
    state.agentConversationId = conversation.id;
  }
  state.agentBusy = true;
  form.elements.content.disabled = true;
  form.querySelector("button[type=submit]").disabled = true;
  const existing = $("#agent-messages").innerHTML;
  $("#agent-messages").innerHTML =
    existing +
    `<article class="agent-message user"><div>${e(content).replaceAll("\n", "<br>")}</div></article>
     <article class="agent-message assistant pending"><div>正在识别车辆信息并调用估价工具……</div></article>`;
  $("#agent-messages").scrollTop = $("#agent-messages").scrollHeight;
  try {
    await api(`/api/agent/conversations/${state.agentConversationId}/messages`, {
      method: "POST",
      body: { content },
    });
    form.reset();
    await openAgentConversation(state.agentConversationId);
  } catch (error) {
    const pending = $("#agent-messages .agent-message.pending");
    if (pending) {
      pending.classList.remove("pending");
      pending.classList.add("error");
      pending.innerHTML = `<div>请求失败：${e(error.message || "请稍后重试")}</div>`;
    }
    throw error;
  } finally {
    state.agentBusy = false;
    form.elements.content.disabled = false;
    form.querySelector("button[type=submit]").disabled = false;
    form.elements.content.focus();
  }
}

function renderAgentMessages(messages) {
  const target = $("#agent-messages");
  if (!messages.length) {
    target.innerHTML = `<div class="agent-empty"><strong>尚无消息</strong></div>`;
    return;
  }
  target.innerHTML = messages.map(renderAgentMessage).join("");
  target.scrollTop = target.scrollHeight;
}

function renderAgentMessage(message) {
  const payload = message.payload || {};
  const content = e(message.content).replaceAll("\n", "<br>");
  const card = payload.valuation ? renderValuationCard(payload) : renderAgentMessageDetails(payload);
  return `
    <article class="agent-message ${e(message.role)}">
      <div class="agent-message-meta">${message.role === "user" ? "用户" : "AI 收车顾问"}</div>
      <div class="agent-message-body">${content}</div>
      ${card}
    </article>`;
}

function renderAgentMessageDetails(payload) {
  const parts = [];
  if (payload.missing_fields?.length) {
    parts.push(
      `<div class="agent-missing">${payload.missing_fields
        .map((item) => `<span>${e(item.label)}</span>`)
        .join("")}</div>`
    );
  }
  if (payload.draft) {
    parts.push(
      `<div class="agent-action-result"><strong>采购草稿 #${e(payload.draft.id)}</strong><span>${e(
        payload.draft.status
      )}</span></div>`
    );
  }
  if (payload.warnings?.length) {
    parts.push(
      `<ul class="agent-warning-list">${payload.warnings.map((item) => `<li>${e(item)}</li>`).join("")}</ul>`
    );
  }
  return parts.join("");
}

function renderAgentProfile(profile) {
  const year =
    profile.license_year === "unknown"
      ? "未知"
      : profile.first_registration_month || profile.license_year;
  const mileage =
    profile.mileage_km === "unknown"
      ? "未知"
      : profile.mileage_km != null
        ? `${Number(profile.mileage_km).toLocaleString("zh-CN")} 公里`
        : "";
  const fields = [
    ["品牌车型", [profile.brand, profile.model].filter(Boolean).join(" ")],
    ["上牌", year],
    ["配置", profile.trim],
    ["里程", mileage],
    ["地区", profile.city],
    ["车况", profile.condition_summary || profile.condition_level],
    ["过户", profile.transfer_count != null ? `${profile.transfer_count} 次` : ""],
  ].filter(([, value]) => value !== undefined && value !== null && value !== "");
  $("#agent-profile").innerHTML = fields.length
    ? `<dl class="agent-profile-list">${fields
        .map(([label, value]) => `<div><dt>${e(label)}</dt><dd>${e(value)}</dd></div>`)
        .join("")}</dl>`
    : `<p class="empty">尚未识别车辆信息</p>`;
}

function renderValuationCard(payload) {
  const valuation = payload.valuation;
  const pricing = valuation.pricing;
  const economics = valuation.economics;
  const evidence = valuation.evidence;
  const confidence = valuation.confidence;
  const comparables = valuation.comparables || [];
  const resultId = Number(payload.result_id);
  return `
    <section class="valuation-card">
      <div class="valuation-card-header">
        <div>
          <span class="badge ${confidence.level === "high" ? "ok" : confidence.level === "medium" ? "warning" : "critical"}">
            ${e(confidence.label)}置信度 ${e(Math.round(Number(confidence.score) * 100))}%
          </span>
          <small>算法 ${e(valuation.engine_version)}</small>
        </div>
        ${
          hasPermission("write")
            ? `<button type="button" class="secondary" data-action="save-agent-draft" data-id="${resultId}">保存采购草稿</button>`
            : ""
        }
      </div>
      <div class="valuation-prices">
        <div><span>建议开价</span><strong>¥${money(pricing.suggested_open_price)}</strong></div>
        <div class="primary"><span>目标收车价</span><strong>¥${money(pricing.target_purchase_price)}</strong></div>
        <div class="ceiling"><span>绝对上限</span><strong>¥${money(pricing.absolute_ceiling_price)}</strong></div>
      </div>
      <div class="valuation-range">
        <span>预计零售价区间</span>
        <strong>¥${money(pricing.retail_p25)} - ¥${money(pricing.retail_p75)}</strong>
        <small>中位数 ¥${money(pricing.retail_p50)}</small>
      </div>
      <dl class="valuation-metrics">
        <div><dt>预计整备</dt><dd>¥${money(economics.expected_reconditioning_cost)}</dd></div>
        <div><dt>预计净利润</dt><dd>¥${money(economics.expected_profit)}</dd></div>
        <div><dt>预计库存</dt><dd>${e(economics.expected_inventory_days)} 天</dd></div>
        <div><dt>30天售出概率</dt><dd>${e((Number(economics.sale_probability_30d) * 100).toFixed(1))}%</dd></div>
        <div><dt>有效样本量</dt><dd>${e(evidence.effective_sample_size)}</dd></div>
        <div><dt>检索层级</dt><dd>${e(evidence.retrieval_tier)}</dd></div>
      </dl>
      <div class="valuation-explanation">
        <h4>主要依据</h4>
        <ul>${valuation.reasons.map((item) => `<li>${e(item)}</li>`).join("")}</ul>
      </div>
      ${
        valuation.warnings.length
          ? `<div class="valuation-warnings"><h4>风险提示</h4><ul>${valuation.warnings
              .map((item) => `<li>${e(item)}</li>`)
              .join("")}</ul></div>`
          : ""
      }
      <details class="valuation-details">
        <summary>查看可比车辆与工具轨迹</summary>
        ${table(
          [
            { label: "车辆", render: (row) => `${e(row.brand)} ${e(row.model)}` },
            { label: "上牌", key: "license_year" },
            { label: "里程", render: (row) => (row.mileage == null ? "" : Number(row.mileage).toLocaleString("zh-CN")) },
            { label: "参考价", render: (row) => money(row.reference_price) },
            { label: "修正价", render: (row) => money(row.adjusted_price) },
            { label: "相似度", render: (row) => `${(Number(row.similarity_score) * 100).toFixed(0)}%` },
          ],
          comparables,
          "没有可展示的可比车辆"
        )}
        <div class="tool-trace">${(payload.tool_trace || [])
          .map((item) => `<span>${e(item.tool)} · ${e(item.status)}</span>`)
          .join("")}</div>
      </details>
    </section>`;
}

async function saveAgentDraft(resultId) {
  if (!confirm("确认按本次估价快照保存采购草稿？")) return;
  const draft = await api(`/api/agent/valuations/${resultId}/draft`, { method: "POST", body: {} });
  notify(`采购草稿 #${draft.id} 已保存`, "success");
}

async function loadSystem() {
  const settings = await api("/api/settings");
  const form = $("#settings-form");
  Object.entries(settings).forEach(([key, value]) => {
    if (form.elements[key]) form.elements[key].value = value;
  });
  if (!hasPermission("settings")) return;
  const [users, audit] = await Promise.all([api("/api/users"), api("/api/audit?limit=100")]);
  state.users = users.items;
  $("#user-list").innerHTML = table(
    [
      { label: "用户名", key: "username" },
      { label: "角色", key: "role_label" },
      { label: "创建时间", key: "created_at" },
      {
        label: "操作",
        className: "actions",
        render: (row) => (row.username === state.user.username ? "<span class=\"muted\">当前账号</span>" : actionButton("删除", "delete-user", row.id)),
      },
    ],
    state.users
  );
  $("#audit-list").innerHTML = table(
    [
      { label: "时间", key: "created_at" },
      { label: "用户", key: "username" },
      { label: "动作", key: "action" },
      { label: "对象", render: (row) => `${e(row.entity_type)}${row.entity_id ? ` #${e(row.entity_id)}` : ""}` },
      { label: "详情", render: (row) => e(formatDetails(row.details)) },
    ],
    audit.items
  );
}

async function saveSettings(event) {
  event.preventDefault();
  await api("/api/settings", { method: "PUT", body: formData(event.currentTarget) });
  await Promise.all([loadInventory(), renderDashboard(), renderStats(), loadSystem()]);
}

async function changePassword(event) {
  event.preventDefault();
  await api("/api/account/password", { method: "PUT", body: formData(event.currentTarget) });
  event.currentTarget.reset();
  state.user.needs_password_change = false;
  $("#password-warning").classList.add("hidden");
  $("#account-dialog").close();
  if (hasModule("system")) await loadSystem();
}

async function createUser(event) {
  event.preventDefault();
  await api("/api/users", { method: "POST", body: formData(event.currentTarget) });
  event.currentTarget.reset();
  await loadSystem();
}

async function removeUser(id) {
  if (!confirm("确认删除该账号？")) return;
  await api(`/api/users/${id}`, { method: "DELETE" });
  notify("账号已删除", "success");
  await loadSystem();
}

async function refreshBusinessViews() {
  if (hasModule("cars") || hasModule("inventory") || hasModule("costs") || hasModule("sales")) {
    await loadAllCars();
  }
  const loaders = [];
  if (hasModule("cars")) loaders.push(loadCars());
  if (hasModule("inventory")) loaders.push(loadInventory());
  if (hasModule("costs")) loaders.push(loadCosts());
  if (hasModule("sales")) loaders.push(loadSales());
  if (hasModule("dashboard")) loaders.push(renderDashboard());
  if (hasModule("stats")) loaders.push(renderStats());
  await Promise.all(loaders);
  if (hasModule("workbench")) renderSalesWorkbench();
}

function actionButton(label, action, id) {
  return `<button class="secondary" data-action="${e(action)}" data-id="${Number(id)}">${e(label)}</button>`;
}

function statusBadge(status) {
  const cls = status === "已售出" ? "ok" : status === "下架" || status === "已退车" ? "neutral" : "";
  return `<span class="badge ${cls}">${e(status)}</span>`;
}

function riskBadge(level, days) {
  const labels = { normal: "正常", warning: "预警", critical: "严重" };
  return `<span class="badge ${e(level)}">${e(labels[level] || level)}｜${e(days)}天</span>`;
}

function scoreBadge(score) {
  const cls = Number(score) >= 70 ? "ok" : Number(score) >= 50 ? "warning" : "critical";
  return `<span class="badge ${cls}">${e(score)}</span>`;
}

function profitText(value) {
  const number = Number(value || 0);
  const cls = number < 0 ? "negative-text" : number > 0 ? "positive-text" : "";
  return `<span class="${cls}">${money(number)}</span>`;
}

function maskPhone(phone) {
  const value = String(phone || "");
  if (value.length < 7) return value;
  return `${value.slice(0, 3)}****${value.slice(-4)}`;
}

function formatDetails(details) {
  return Object.entries(details || {})
    .map(([key, value]) => `${key}=${typeof value === "object" ? JSON.stringify(value) : value}`)
    .join("，");
}

function attachmentLink(value) {
  if (!value) return "";
  try {
    const url = new URL(value, window.location.origin);
    if (!["http:", "https:"].includes(url.protocol)) return "";
    return `<a href="${e(url.href)}" target="_blank" rel="noopener noreferrer">查看</a>`;
  } catch {
    return "";
  }
}

window.addEventListener("unhandledrejection", (event) => {
  event.preventDefault();
  notify(event.reason?.message || "页面操作失败", "error");
});

boot();
