// The two charts below the plant. Plain SVG, drawn again when the data changes.

const COLOUR = { inlet: "#f58a4b", supply: "#4c9bf5", weather: "#e3eaf0", free: "#2cc7a0", chiller: "#4c9bf5",
  tank: "#f58a4b", grid: "#26323c", muted: "#93a3b0" };
const tip = document.getElementById("tip");

function startChart(svg) {
  const width = svg.clientWidth, height = svg.clientHeight;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.replaceChildren();
  return { width, height };
}

function linePath(points) {
  return points.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");
}

// Legend: coloured line, name in text colour
function legend(svg, x, items) {
  for (const [name, colour] of items) {
    add(svg, "rect", { x, y: 6, width: 14, height: 3, fill: colour });
    const text = add(svg, "text", { x: x + 19, y: 12, class: "muted" }, name);
    x += 19 + text.getComputedTextLength() + 16;
  }
}

function showTip(event, text) {
  tip.hidden = false;
  tip.textContent = text;
  const left = Math.min(event.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  tip.style.left = left + "px";
  tip.style.top = event.clientY - tip.offsetHeight - 10 + "px";
}

// One hover line for each chart. "find" gives the x position and the text for the mouse.
const hover = {};
function setHover(svg, find, top, bottom) {
  const line = add(svg, "line", { y1: top, y2: bottom, stroke: COLOUR.muted, "stroke-width": 1, visibility: "hidden" });
  hover[svg.id] = { line, find };
  if (svg.dataset.ready) return;
  svg.dataset.ready = "yes";
  svg.addEventListener("mousemove", event => {
    const now = hover[svg.id];
    const found = now.find(event.clientX - svg.getBoundingClientRect().left);
    if (!found) return;
    now.line.setAttribute("x1", found.x);
    now.line.setAttribute("x2", found.x);
    now.line.setAttribute("visibility", "visible");
    showTip(event, found.text);
  });
  svg.addEventListener("mouseleave", () => {
    tip.hidden = true;
    hover[svg.id].line.setAttribute("visibility", "hidden");
  });
}

function drawTrend(trend, limitC) {
  const svg = document.getElementById("trend");
  const { width, height } = startChart(svg);
  const left = 28, right = width - 8, top = 24, bottom = height - 22;
  const x = minutes => left + (minutes + 120) / 120 * (right - left);
  const y = tempC => bottom - (tempC - 5) / 25 * (bottom - top);
  for (const temp of [5, 10, 15, 20, 25, 30]) {
    add(svg, "line", { x1: left, x2: right, y1: y(temp), y2: y(temp), stroke: COLOUR.grid });
    add(svg, "text", { x: left - 6, y: y(temp) + 4, "text-anchor": "end", class: "muted" }, temp);
  }
  for (const minutes of [-120, -60, 0]) {
    const anchor = minutes === 0 ? "end" : minutes === -120 ? "start" : "middle";
    add(svg, "text", { x: x(minutes), y: height - 6, "text-anchor": anchor, class: "muted" },
      minutes ? `${minutes} min` : "now");
  }
  add(svg, "line", { x1: left, x2: right, y1: y(limitC), y2: y(limitC), stroke: "#ff5a52", "stroke-dasharray": "5 4" });
  add(svg, "text", { x: right, y: y(limitC) - 5, "text-anchor": "end", class: "muted" }, `Limit ${limitC} °C`);
  const shown = trend.filter(row => row[0] >= -120);
  add(svg, "path", { d: linePath(shown.map(r => [x(r[0]), y(r[1])])), fill: "none", stroke: COLOUR.inlet, "stroke-width": 2 });
  add(svg, "path", { d: linePath(shown.map(r => [x(r[0]), y(r[2])])), fill: "none", stroke: COLOUR.supply, "stroke-width": 2 });
  legend(svg, left, [["Server inlet °C", COLOUR.inlet], ["Chilled water °C", COLOUR.supply]]);
  setHover(svg, mouseX => {
    if (!shown.length) return null;
    const row = shown.reduce((a, b) => Math.abs(x(b[0]) - mouseX) < Math.abs(x(a[0]) - mouseX) ? b : a);
    return { x: x(row[0]), text: `${row[0].toFixed(0)} min\nServer inlet ${row[1].toFixed(1)} °C\nChilled water ${row[2].toFixed(1)} °C` };
  }, top, bottom);
}

function clockText(date) { return date.toISOString().slice(11, 16); }

function drawPlan(plan) {
  const svg = document.getElementById("plan");
  const { width, height } = startChart(svg);
  const left = 92, right = width - 10;
  const x = hours => left + hours / 24 * (right - left);
  const start = new Date(plan.made_at);
  const n = plan.begin_h.length;

  // 1. Weather forecast and planned water temperature
  const top = 24, middle = 112;
  const lowest = Math.floor(Math.min(...plan.wet_bulb_c, 6) / 5) * 5;
  const highest = Math.ceil(Math.max(...plan.wet_bulb_c, ...plan.supply_c) / 5) * 5;
  const y = tempC => middle - (tempC - lowest) / (highest - lowest) * (middle - top);
  const step = highest - lowest > 20 ? 10 : 5;
  for (let temp = lowest; temp <= highest; temp += step) {
    add(svg, "line", { x1: left, x2: right, y1: y(temp), y2: y(temp), stroke: COLOUR.grid });
    add(svg, "text", { x: left - 6, y: y(temp) + 4, "text-anchor": "end", class: "muted" }, `${temp} °C`);
  }
  const steps = [];
  for (let i = 0; i < n; i++) steps.push([x(plan.begin_h[i]), y(plan.supply_c[i])], [x(plan.end_h[i]), y(plan.supply_c[i])]);
  add(svg, "path", { d: linePath(steps), fill: "none", stroke: COLOUR.supply, "stroke-width": 2 });
  add(svg, "path", { d: linePath(plan.middle_h.map((h, i) => [x(h), y(plan.wet_bulb_c[i])])), fill: "none",
    stroke: COLOUR.weather, "stroke-width": 2 });
  legend(svg, left, [["Wet-bulb forecast", COLOUR.weather], ["Planned chilled water", COLOUR.supply], ["Tank", COLOUR.tank]]);

  // 2. Planned units
  const row = (name, yRow) => add(svg, "text", { x: left - 6, y: yRow + 12, "text-anchor": "end", class: "muted" }, name);
  row("Free cooling", 122);
  row("Chillers", 142);
  for (let i = 0; i < n; i++) {
    const place = { x: x(plan.begin_h[i]), width: Math.max(x(plan.end_h[i]) - x(plan.begin_h[i]) - 1, 1), height: 15 };
    add(svg, "rect", { ...place, y: 122, fill: plan.free_cooling[i] ? COLOUR.free : COLOUR.grid });
    add(svg, "rect", { ...place, y: 142, fill: COLOUR.chiller, "fill-opacity": [0.08, 0.5, 1][plan.chillers[i]] });
    if (place.width > 12) {
      add(svg, "text", { x: place.x + place.width / 2, y: 154, "text-anchor": "middle",
        style: `font-size:12px;fill:${plan.chillers[i] === 2 ? "#08131f" : "#e3eaf0"}` }, plan.chillers[i]);
    }
  }

  // 3. Tank
  const tankTop = 166, tankBottom = height - 24;
  const yTank = percent => tankBottom - percent / 100 * (tankBottom - tankTop);
  row("Tank cold", tankTop + 4);
  add(svg, "line", { x1: left, x2: right, y1: tankBottom, y2: tankBottom, stroke: COLOUR.grid });
  add(svg, "line", { x1: left, x2: right, y1: tankTop, y2: tankTop, stroke: COLOUR.grid });
  const level = plan.tank_percent.map((p, i) => [x(plan.end_h[i]), yTank(p)]);
  add(svg, "path", { d: linePath(level), fill: "none", stroke: COLOUR.tank, "stroke-width": 2 });
  add(svg, "text", { x: right, y: tankTop + 12, "text-anchor": "end", class: "muted" }, "100 %");

  for (let hours = 0; hours <= 24; hours += 3) {
    const anchor = hours === 0 ? "start" : hours === 24 ? "end" : "middle";
    add(svg, "text", { x: x(hours), y: height - 6, "text-anchor": anchor, class: "muted" },
      clockText(new Date(start.getTime() + hours * 3600e3)));
  }
  add(svg, "line", { id: "plannow", y1: top, y2: tankBottom, stroke: "#f2c14e", "stroke-width": 1.5 });
  setHover(svg, mouseX => {
    const i = plan.end_h.findIndex(end => mouseX <= x(end));
    if (mouseX < left || i < 0) return null;
    const time = clockText(new Date(start.getTime() + plan.begin_h[i] * 3600e3));
    return { x: x(plan.middle_h[i]), text: `${time} UTC\nWet-bulb ${plan.wet_bulb_c[i].toFixed(1)} °C\n`
      + `Chilled water ${plan.supply_c[i].toFixed(1)} °C\nChillers ${plan.chillers[i]}\n`
      + `Free cooling ${plan.free_cooling[i] ? "on" : "off"}\nTank ${plan.tank_percent[i].toFixed(0)} % cold` };
  }, top, tankBottom);
  movePlanNow(plan.age_h);
}

function movePlanNow(ageHours) {
  const svg = document.getElementById("plan"), line = document.getElementById("plannow");
  if (!line) return;
  const position = 92 + Math.min(ageHours, 24) / 24 * (svg.clientWidth - 102);
  line.setAttribute("x1", position);
  line.setAttribute("x2", position);
}
