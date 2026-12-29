// Draws the plant once and changes colours and values with every snapshot.

const SVG = "http://www.w3.org/2000/svg";

function add(parent, tag, attributes = {}, text) {
  const element = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  if (text !== undefined) element.textContent = text;
  parent.appendChild(element);
  return element;
}

// Water temperature to colour: blue at 8 °C, grey at 16 °C, orange at 24 °C.
function waterColour(tempC) {
  const cold = [59, 142, 245], middle = [176, 188, 199], warm = [240, 110, 58];
  const x = Math.max(-1, Math.min(1, (tempC - 16) / 8));
  const end = x < 0 ? cold : warm;
  const mix = middle.map((m, i) => Math.round(m + (end[i] - m) * Math.abs(x)));
  return `rgb(${mix.join(",")})`;
}

// "TRIPPED" stays, everything between off and running is "moving".
function look(state) {
  if (state === "TRIPPED" || state === "running") return state;
  return state === "off" || state === "standby" ? "off" : "moving";
}

const plantSvg = document.getElementById("plant");
const pipes = {};
const parts = { chillers: [], chw: [], cw: [] };

// "crossing" is the part that passes over another pipe. A wide dark line below it
// shows that the two are not connected.
function pipe(name, path, crossing) {
  if (crossing) add(plantSvg, "path", { d: crossing, class: "casing" });
  const line = add(plantSvg, "path", { d: path, class: "pipe" });
  const flow = add(plantSvg, "path", { d: path, class: "flow still" });
  (pipes[name] ??= []).push({ line, flow });
}

function setPipe(name, tempC, flows) {
  for (const { line, flow } of pipes[name]) {
    line.style.stroke = flows ? waterColour(tempC) : "";
    flow.classList.toggle("still", !flows);
  }
}

function label(x, y, anchor = "start", cls = "") {
  return add(plantSvg, "text", { x, y, "text-anchor": anchor, class: cls });
}

function rotor(x, y, radius, blades) {
  const group = add(plantSvg, "g", { class: "rotor" });
  // The circle keeps the box around the blades square, so they turn around the middle.
  add(group, "circle", { cx: x, cy: y, r: radius, fill: "none" });
  for (let i = 0; i < blades; i++) {
    add(group, "ellipse", { cx: x, cy: y - radius / 2, rx: radius / 4.5, ry: radius / 2,
      transform: `rotate(${i * 360 / blades} ${x} ${y})` });
  }
  return group;
}

function pump(list, number, x, y) {
  const circle = add(plantSvg, "circle", { cx: x, cy: y, r: 17, class: "unit" });
  list.push({ circle, rotor: rotor(x, y, 12, 3), text: label(x, y + 31, "middle", "muted"), number });
}

function drawPlant() {
  // Tower water: tower, pumps, free cooling heat exchanger or bypass, condensers, tower
  pipe("tower_supply", "M70 185 V415 M70 285 H190 M70 350 H190 M70 415 H190");
  pipe("tower_supply", "M190 415 V285");
  pipe("bypass", "M190 285 V245 H400");
  pipe("hx_in", "M190 415 V480 H290");
  pipe("hx_out", "M360 480 H400 V245");
  pipe("tower_return", "M430 345 V25 H165 V48");
  pipe("condenser_in", "M400 245 V125");
  pipe("condenser_in", "M400 385 V245");
  for (let i = 0; i < 3; i++) {
    const y = 60 + 130 * i;
    pipe("cond_in_" + i, `M400 ${y + 65} H480`, i < 2 && `M420 ${y + 65} H440`);
    pipe("cond_out_" + i, `M480 ${y + 25} H430`);
  }
  // Chilled water: hall, pumps, heat exchanger, chillers, hall
  pipe("chw_return", "M1050 330 V545 M1050 425 H890 M1050 485 H890 M1050 545 H890");
  pipe("chw_return", "M890 425 V545 H360");
  pipe("chiller_inlet", "M360 508 H740 V125");
  pipe("chw_supply", "M710 345 V25 H1050 V60");
  for (let i = 0; i < 3; i++) {
    const y = 60 + 130 * i;
    pipe("evap_in_" + i, `M740 ${y + 65} H680`, i < 2 && `M720 ${y + 65} H700`);
    pipe("evap_out_" + i, `M680 ${y + 25} H710`);
  }
  pipe("tank_cold", "M790 25 V365 H845 V330");
  pipe("tank_warm", "M845 110 V85 H910 V380 H1050");

  // Cooling tower
  parts.tower = add(plantSvg, "path", { d: "M40 185 L58 48 H182 L200 185 Z", class: "unit" });
  parts.towerRotor = rotor(120, 105, 34, 5);
  label(120, 173, "middle", "name").textContent = "Cooling tower";
  parts.towerFan = label(92, 208);
  parts.towerHeat = label(92, 226, "start", "muted");

  // Pumps
  for (let i = 0; i < 3; i++) pump(parts.cw, i + 1, 130, 285 + 65 * i);
  for (let i = 0; i < 3; i++) pump(parts.chw, i + 1, 970, 425 + 60 * i);
  label(20, 470, "start", "muted").textContent = "Condenser water";
  label(20, 486, "start", "muted").textContent = "pumps";
  label(1072, 480, "start", "muted").textContent = "Chilled";
  label(1072, 496, "start", "muted").textContent = "water pumps";

  // Chillers
  for (let i = 0; i < 3; i++) {
    const y = 60 + 130 * i;
    const box = add(plantSvg, "rect", { x: 480, y, width: 200, height: 92, rx: 5, class: "unit" });
    label(494, y + 22, "start", "name").textContent = `Chiller ${i + 1}`;
    parts.chillers.push({ box, state: label(666, y + 22, "end"), cooling: label(494, y + 50),
      power: label(494, y + 68), hours: label(494, y + 84, "start", "muted") });
  }

  // Free cooling heat exchanger
  parts.hx = add(plantSvg, "rect", { x: 290, y: 455, width: 70, height: 110, rx: 3, class: "unit" });
  for (let x = 302; x < 355; x += 12) {
    add(plantSvg, "path", { d: `M${x} 465 V555`, stroke: "#3a4853", "stroke-width": 2 });
  }
  parts.valve = add(plantSvg, "path", { d: "M228 470 L252 490 V470 L228 490 Z", class: "unit" });
  label(278, 520, "end", "name").textContent = "Free cooling";
  parts.hxState = label(278, 538, "end");
  parts.hxPower = label(278, 556, "end");

  // Tank: warm water above, cold water below
  parts.warm = add(plantSvg, "rect", { x: 810, y: 110, width: 70, height: 220 });
  parts.cold = add(plantSvg, "rect", { x: 810, y: 110, width: 70, height: 220 });
  add(plantSvg, "rect", { x: 810, y: 110, width: 70, height: 220, rx: 6, fill: "none", stroke: "#93a3b0", "stroke-width": 2 });
  label(820, 388, "middle", "name").textContent = "Tank";
  parts.tankLevel = label(820, 405, "middle");
  parts.tankFlow = label(820, 422, "middle", "muted");

  // Server hall
  parts.hall = add(plantSvg, "rect", { x: 950, y: 60, width: 200, height: 270, rx: 5, class: "unit" });
  label(964, 84, "start", "name").textContent = "Server hall";
  for (let i = 0; i < 6; i++) {
    const x = 966 + i * 29;
    add(plantSvg, "rect", { x, y: 98, width: 23, height: 62, rx: 2, fill: "#0d1318", stroke: "#3a4853" });
    for (let y = 106; y < 156; y += 9) add(plantSvg, "rect", { x: x + 4, y, width: 15, height: 3, fill: "#2f6e60" });
  }
  label(964, 186, "start", "muted").textContent = "Server inlet";
  parts.inlet = label(964, 216);
  parts.inlet.style.fontSize = "28px";
  parts.inlet.style.fontWeight = "600";
  parts.limit = label(964, 236, "start", "muted");
  add(plantSvg, "rect", { x: 964, y: 246, width: 172, height: 6, rx: 3, fill: "#0d1318" });
  parts.inletBar = add(plantSvg, "rect", { x: 964, y: 246, width: 0, height: 6, rx: 3 });
  parts.it = label(964, 276);
  parts.fans = label(964, 296);
  parts.returnAir = label(964, 316, "start", "muted");

  // Temperatures at the pipes
  parts.temps = {
    tower_supply: label(82, 262, "start"), tower_return: label(290, 17, "middle"),
    condenser_in: label(392, 440, "end"), chw_supply: label(925, 17, "middle"),
    chw_return: label(640, 562, "middle"), chiller_inlet: label(570, 500, "middle"),
  };
  parts.setpoint = label(1062, 40, "start", "muted");

  // Colour scale
  const gradient = add(add(plantSvg, "defs"), "linearGradient", { id: "scale" });
  for (const [offset, temp] of [[0, 8], [0.5, 16], [1, 24]]) {
    add(gradient, "stop", { offset, "stop-color": waterColour(temp) });
  }
  add(plantSvg, "rect", { x: 480, y: 588, width: 200, height: 8, rx: 4, fill: "url(#scale)" });
  label(472, 597, "end", "muted").textContent = "Water 8 °C";
  label(688, 597, "start", "muted").textContent = "24 °C";
}

function setUnit(shape, state) { shape.setAttribute("class", "unit " + look(state)); }

function showPumps(list, values) {
  values.forEach((value, i) => {
    const part = list[i];
    setUnit(part.circle, value.state);
    part.rotor.setAttribute("class", "rotor " + look(value.state));
    part.rotor.style.animationDuration = 1.2 / Math.max(value.speed_percent / 100, 0.2) + "s";
    const detail = value.state === "running" ? `${value.speed_percent} %, ${value.power_kw.toFixed(1)} kW` : value.state;
    part.text.textContent = `${part.number}: ${detail}`;
    part.text.setAttribute("class", value.state === "TRIPPED" ? "TRIPPED" : "muted");
  });
}

function showPlant(p) {
  const water = p.water_c, open = p.free_cooling.open;
  const cw = p.flow_m3_per_h.cw > 0, chw = p.flow_m3_per_h.chw > 0;
  setPipe("tower_supply", water.tower_supply, cw);
  setPipe("bypass", water.tower_supply, cw && !open);
  setPipe("hx_in", water.tower_supply, cw && open);
  setPipe("hx_out", water.condenser_in, cw && open);
  setPipe("condenser_in", water.condenser_in, cw);
  // Without free cooling the water comes from the bypass and flows down to chiller 3.
  pipes.condenser_in[1].flow.style.animationDirection = open ? "normal" : "reverse";
  setPipe("tower_return", water.tower_return, cw);
  setPipe("chw_return", water.chw_return, chw);
  setPipe("chiller_inlet", water.chiller_inlet, chw);
  setPipe("chw_supply", water.chw_supply, chw);
  setPipe("tank_cold", p.tank.flow_m3_per_h > 0 ? water.chw_supply : p.tank.cold_c, p.tank.flow_m3_per_h !== 0);
  setPipe("tank_warm", p.tank.flow_m3_per_h > 0 ? p.tank.warm_c : water.chw_return, p.tank.flow_m3_per_h !== 0);
  // The drawn direction is discharging for the warm pipe and charging for the cold one.
  const charging = p.tank.flow_m3_per_h > 0;
  pipes.tank_cold[0].flow.style.animationDirection = charging ? "normal" : "reverse";
  pipes.tank_warm[0].flow.style.animationDirection = charging ? "normal" : "reverse";

  p.chillers.forEach((chiller, i) => {
    const part = parts.chillers[i], wet = !["off", "TRIPPED"].includes(chiller.state);
    setUnit(part.box, chiller.state);
    part.state.textContent = chiller.state;
    part.state.setAttribute("class", look(chiller.state));
    part.cooling.textContent = `Cooling ${chiller.cooling_kw} kW`;
    part.power.textContent = `Electric ${chiller.power_kw} kW`;
    part.hours.textContent = `${chiller.run_hours.toFixed(1)} run hours`;
    setPipe("cond_in_" + i, water.condenser_in, cw && wet);
    setPipe("cond_out_" + i, water.tower_return, cw && wet);
    setPipe("evap_in_" + i, water.chiller_inlet, chw && wet);
    setPipe("evap_out_" + i, water.chw_supply, chw && wet);
  });
  showPumps(parts.cw, p.cw_pumps);
  showPumps(parts.chw, p.chw_pumps);

  setUnit(parts.tower, p.tower.state);
  parts.towerRotor.setAttribute("class", "rotor " + look(p.tower.state));
  parts.towerRotor.style.animationDuration = 1.6 / Math.max(p.tower.fan_percent / 100, 0.2) + "s";
  parts.towerFan.textContent = p.tower.state === "running"
    ? `Fan ${p.tower.fan_percent} %, ${p.tower.power_kw.toFixed(1)} kW` : `Fan ${p.tower.state}`;
  parts.towerHeat.textContent = `Heat to the air ${p.tower.heat_kw} kW`;

  setUnit(parts.hx, open ? "running" : "off");
  setUnit(parts.valve, open ? "running" : "off");
  parts.hxState.textContent = open ? "valve open" : "valve closed";
  parts.hxState.setAttribute("class", open ? "running" : "muted");
  parts.hxPower.textContent = `${p.free_cooling.cooling_kw} kW`;

  const height = 220 * p.tank.cold_percent / 100;
  parts.cold.setAttribute("y", 330 - height);
  parts.cold.setAttribute("height", height);
  parts.cold.setAttribute("fill", waterColour(p.tank.cold_c));
  parts.warm.setAttribute("fill", waterColour(p.tank.warm_c));
  parts.tankLevel.textContent = `${Math.round(p.tank.cold_percent)} % cold`;
  const flow = Math.abs(p.tank.flow_m3_per_h).toFixed(0);
  parts.tankFlow.textContent = flow === "0" ? "resting" : `${charging ? "charging" : "discharging"} ${flow} m³/h`;

  const hall = p.hall, tooWarm = hall.inlet_c > hall.limit_c;
  setUnit(parts.hall, tooWarm ? "TRIPPED" : "running");
  parts.inlet.textContent = `${hall.inlet_c.toFixed(1)} °C`;
  parts.inlet.setAttribute("class", tooWarm ? "TRIPPED" : "");
  parts.limit.textContent = `Limit ${hall.limit_c} °C`;
  // The bar goes from 18 °C to the limit.
  const share = Math.max(0, Math.min(1, (hall.inlet_c - 18) / (hall.limit_c - 18)));
  parts.inletBar.setAttribute("width", 172 * share);
  parts.inletBar.setAttribute("fill", tooWarm ? "#ff5a52" : share > 0.94 ? "#f2c14e" : "#2cc7a0");
  parts.it.textContent = `IT load ${hall.it_load_kw} kW`;
  parts.fans.textContent = `Server fans +${hall.fan_extra_kw.toFixed(1)} kW`;
  parts.returnAir.textContent = `Return air ${hall.return_air_c.toFixed(1)} °C`;

  for (const [name, text] of Object.entries(parts.temps)) text.textContent = `${water[name].toFixed(1)} °C`;
  parts.setpoint.textContent = `Setpoint ${p.chw_setpoint_c.toFixed(1)} °C`;
}

drawPlant();
