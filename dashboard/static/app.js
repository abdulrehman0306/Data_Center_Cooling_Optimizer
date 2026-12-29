// Connection to the server, buttons and lists.

const $ = id => document.getElementById(id);
let socket, info, drawnPlan = "", drawnTrend = "", last = null;

function send(what, value) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ do: what, value }));
}

function element(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

function banner(text, isError = false) {
  $("banner").hidden = !text;
  $("banner").textContent = text ?? "";
  $("banner").className = isError ? "error" : "";
  // With a banner the values are old. They must not look like live values.
  document.body.classList.toggle("stale", Boolean(text));
}

// Lists are only built again when they change, so that scrolling works.
function fill(list, rows, make) {
  const key = JSON.stringify(rows);
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.replaceChildren(...rows.map(make));
}

function lineWithTime(row, cls) {
  const li = element("li", undefined, cls);
  li.append(element("time", row.time.slice(11, 19)), row.text);
  return li;
}

function showTop(data) {
  const top = data.top;
  $("pue").textContent = top.pue.toFixed(3);
  $("energy").textContent = top.total_kwh < 10000 ? `${Math.round(top.total_kwh)} kWh` : `${(top.total_kwh / 1000).toFixed(1)} MWh`;
  $("total").textContent = `${top.total_power_kw} kW`;
  $("power").textContent = `${top.cooling_power_kw} kW`;
  $("fans").textContent = `+${top.server_fan_extra_kw.toFixed(1)} kW`;
  $("air").textContent = `${top.air_temp_c.toFixed(1)} °C`;
  $("wetbulb").textContent = `${top.wet_bulb_c.toFixed(1)} °C`;
  $("mode").textContent = top.mode;
  const who = top.control_mode === 2 ? "follows the optimizer" : "works alone with safe setpoints";
  $("control").textContent = `${data.controller} ${who}`;
  $("clock").textContent = data.clock.slice(11, 19);
  $("date").textContent = `${data.clock.slice(0, 10)} (UTC)`;
  $("realspeed").textContent = data.phase === "paused" ? "(paused)" : `(now ${data.real_speed}x)`;
  for (const button of $("speeds").children) {
    const isPause = button.dataset.pause;
    button.classList.toggle("on", isPause ? data.phase === "paused" : +button.dataset.speed === data.speed);
  }
}

function showScenario(scenario) {
  for (const button of $("scenarios").children) {
    button.classList.toggle("on", (button.dataset.name || null) === (scenario?.name ?? null));
  }
  $("progress").hidden = !scenario;
  if (scenario) $("progress").firstElementChild.style.width = scenario.percent + "%";
  const result = scenario?.result;
  $("result").hidden = !result;
  if (!result) return;
  const stable = result.seconds_until_stable;
  const rows = [
    ["Stable again after", /^\d/.test(stable) ? `${stable} s` : stable],
    ["Highest server inlet", `${result.highest_server_inlet_c.toFixed(1)} °C`],
    ["Broken limits", result.broken_limits],
    ["Cooling energy", `${Math.round(result.cooling_kwh)} kWh`],
  ];
  $("result").replaceChildren(...rows.flatMap(([name, value]) => [element("dt", name), element("dd", value)]));
}

function showLists(data) {
  $("alarmcount").textContent = data.alarms.length ? `(${data.alarms.length})` : "";
  if (data.alarms.length) {
    fill($("alarms"), data.alarms, row => {
      const li = lineWithTime(row, row.state);
      li.append(` (${row.state})`);
      return li;
    });
  } else {
    fill($("alarms"), ["none"], () => element("li", "No alarms", "none"));
  }
  fill($("messages"), data.messages, row => lineWithTime(row));
}

function showCompare(c) {
  const highest = Math.max(c.baseline_kw, c.optimizer_kw, 1);
  const box = element("div", undefined, "now");
  for (const [name, kw, colour] of [["Baseline, calculated", c.baseline_kw, "#93a3b0"], ["Optimizer, now", c.optimizer_kw, "#4c9bf5"]]) {
    const track = element("div", undefined, "track"), bar = element("i");
    bar.style.width = 100 * kw / highest + "%";
    bar.style.background = colour;
    track.append(bar);
    box.append(element("span", name), element("b", `${kw} kW`), track);
  }
  const text = `Total since the start: ${Math.round(c.optimizer_total_kwh)} kWh, baseline ${Math.round(c.baseline_total_kwh)} kWh `
    + `(cooling ${Math.round(c.optimizer_kwh)} and ${Math.round(c.baseline_kwh)} kWh, without the tank).`;
  $("now").replaceChildren(box, element("p", text, "note"));
}

function showYear(rows) {
  const head = element("tr");
  head.append(...["Year 2025, MWh", "Cooling", "Fans", "Total", "PUE"].map(t => element("th", t)));
  $("year").replaceChildren(head, ...rows.map(row => {
    const tr = element("tr");
    tr.append(element("td", row.name), element("td", row.cooling_mwh), element("td", row.server_fan_mwh),
      element("td", row.total_mwh), element("td", row.pue.toFixed(3)));
    return tr;
  }));
}

function show(data) {
  last = data;
  if (data.phase === "starting" || data.phase === "error") {
    const isError = data.phase === "error";
    banner(isError ? `Stopped. ${data.text}. Choose a scenario or "Normal operation" to start again.`
      : `${data.text} (${data.percent} %)`, isError);
    return;
  }
  banner(null);
  document.body.classList.toggle("paused", data.phase === "paused");
  showTop(data);
  showPlant(data.plant);
  showScenario(data.scenario);
  showLists(data);
  showCompare(data.compare);
  drawCharts(data);
}

function drawCharts(data, always = false) {
  const newest = data.trend.at(-1);
  const trendKey = data.clock.slice(0, 16) + data.trend.length + newest;
  if (always || trendKey !== drawnTrend) {
    drawnTrend = trendKey;
    drawTrend(data.trend, data.plant.hall.limit_c);
  }
  if (data.plan) {
    if (always || data.plan.made_at !== drawnPlan) {
      drawnPlan = data.plan.made_at;
      drawPlan(data.plan);
    }
    movePlanNow(data.plan.age_h);
    const minutes = Math.round(data.plan.age_h * 60);
    $("planage").textContent = `(made ${minutes} min ago)`;
  }
}

function connect() {
  socket = new WebSocket(`ws://${location.host}/ws`);
  socket.onmessage = event => show(JSON.parse(event.data));
  socket.onclose = () => {
    banner("No connection to the server. Trying again.", true);
    setTimeout(connect, 2000);
  };
}

async function start() {
  info = await (await fetch("/api/info")).json();
  const normal = element("button", "Normal operation");
  normal.onclick = () => send("live");
  $("scenarios").append(normal, ...info.scenarios.map(s => {
    const button = element("button", s.title);
    button.dataset.name = s.name;
    button.onclick = () => send("scenario", s.name);
    return button;
  }));
  const pause = element("button", "Pause");
  pause.dataset.pause = "yes";
  pause.onclick = () => send("pause", last?.phase !== "paused");
  $("speeds").append(pause, ...info.speeds.map(speed => {
    const button = element("button", speed + "x");
    button.dataset.speed = speed;
    button.onclick = () => { send("speed", speed); send("pause", false); };
    return button;
  }));
  for (const button of document.querySelectorAll("[data-do]")) button.onclick = () => send(button.dataset.do);
  showYear(info.year);
  window.addEventListener("resize", () => { if (last?.plant) drawCharts(last, true); });
  connect();
}

start().catch(error => banner(`The page could not start: ${error.message}`, true));
