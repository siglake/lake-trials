// Modeled monthly cost against cold searches a month, on two logarithmic axes.
// One line an engine, named at its end. The table above the chart is its table view.

const volumes = [10, 100, 1_000, 10_000, 100_000];
const lowPower = 1,
  highPower = 5;

function dollars(value) {
  if (value >= 10) return "$" + Math.round(value).toLocaleString("en-US");
  return "$" + value.toFixed(2);
}
function tick(value) {
  if (value >= 1000) return "$" + Math.round(value / 1000) + "k";
  return "$" + (value < 1 ? value.toFixed(2) : Math.round(value));
}
function searches(volume) {
  const rounded = volume >= 1000 ? Math.round(volume / 100) * 100 : Math.round(volume / 10) * 10;
  return rounded.toLocaleString("en-US");
}

export function mountCostChart(canvas, tip, getSeries) {
  let hover = null;
  let geometry = null;

  function series() {
    return getSeries().map((entrant) => ({
      id: entrant.id,
      name: entrant.name,
      cost: (volume) => entrant.whole.ingest_cost + entrant.whole.live_cost + (volume / 1_000) * entrant.whole.search_cost,
    }));
  }

  function draw() {
    const { width, height } = canvas.getBoundingClientRect();
    const lines = series();
    if (!width || !height) return;
    const context = canvas.getContext("2d");
    if (!context) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    geometry = null;
    if (!lines.length) return;
    const style = getComputedStyle(canvas);
    const color = (name) => style.getPropertyValue(name).trim();
    const family = style.fontFamily;
    const last = volumes.at(-1);
    const nameFont = "500 12px " + family,
      valueFont = "600 12px " + family;
    const labelWidth = (line) => {
      context.font = nameFont;
      const name = context.measureText(line.name + " ").width;
      context.font = valueFont;
      return name + context.measureText(dollars(line.cost(last))).width;
    };
    const labelRoom = Math.max(...lines.map(labelWidth)) + 22;
    const left = 52,
      right = width - labelRoom,
      top = 10,
      bottom = height - 46;
    // Ticks at 1 and 3 of each decade, the range closed on the nearest of them outside the data.
    const least = Math.min(...lines.map((line) => line.cost(volumes[0]))),
      most = Math.max(...lines.map((line) => line.cost(last)));
    const steps = [];
    for (let exponent = Math.floor(Math.log10(least)) - 1; exponent <= Math.ceil(Math.log10(most)) + 1; exponent++) steps.push(10 ** exponent, 3 * 10 ** exponent);
    const ticks = steps.filter((step, index) => steps[index + 1] > least && steps[index - 1] < most);
    const low = Math.log10(ticks[0]),
      high = Math.log10(ticks.at(-1));
    const x = (power) => left + ((right - left) * (power - lowPower)) / (highPower - lowPower);
    const y = (value) => bottom - ((bottom - top) * (Math.log10(value) - low)) / (high - low || 1);
    geometry = { left, right, top, bottom, x, lines };

    // Recessive grid and axes.
    context.lineWidth = 1;
    context.font = "11px " + family;
    context.textBaseline = "middle";
    context.textAlign = "right";
    for (const value of ticks) {
      const level = Math.round(y(value)) + 0.5;
      context.strokeStyle = color("--line");
      context.beginPath();
      context.moveTo(left, level);
      context.lineTo(right, level);
      context.stroke();
      context.fillStyle = color("--muted");
      context.fillText(tick(value), left - 8, level);
    }
    context.textAlign = "center";
    context.textBaseline = "top";
    for (const volume of volumes) {
      const at = Math.round(x(Math.log10(volume))) + 0.5;
      context.strokeStyle = color("--line");
      context.setLineDash([2, 3]);
      context.beginPath();
      context.moveTo(at, top);
      context.lineTo(at, bottom);
      context.stroke();
      context.setLineDash([]);
      const label = volume >= 1_000 ? volume / 1_000 + "k" : String(volume);
      context.fillStyle = color("--muted");
      context.fillText(label, at, bottom + 8);
    }
    context.font = "600 11px " + family;
    context.fillStyle = color("--sub");
    if ("letterSpacing" in context) context.letterSpacing = "0.22px";
    context.fillText("COLD SEARCHES A MONTH", (left + right) / 2, bottom + 27);
    if ("letterSpacing" in context) context.letterSpacing = "0px";

    // The lines.
    context.lineJoin = "round";
    context.lineCap = "round";
    for (const line of lines) {
      context.strokeStyle = color("--engine-" + line.id);
      context.lineWidth = 2;
      context.beginPath();
      for (let step = 0; step <= 160; step++) {
        const power = lowPower + ((highPower - lowPower) * step) / 160;
        const point = [x(power), y(line.cost(10 ** power))];
        if (step === 0) context.moveTo(...point);
        else context.lineTo(...point);
      }
      context.stroke();
    }

    // Each line is named at its end, in text color. Labels that would touch are moved apart.
    const ends = lines.map((line) => ({ line, at: y(line.cost(last)) })).sort((a, b) => a.at - b.at);
    ends.forEach((end) => (end.label = end.at));
    for (let index = 1; index < ends.length; index++) ends[index].label = Math.max(ends[index].label, ends[index - 1].label + 15);
    const overflow = ends.length ? ends.at(-1).label - (bottom - 2) : 0;
    if (overflow > 0) {
      ends.at(-1).label -= overflow;
      for (let index = ends.length - 2; index >= 0; index--) ends[index].label = Math.min(ends[index].label, ends[index + 1].label - 15);
    }
    context.textAlign = "left";
    context.textBaseline = "middle";
    for (const end of ends) {
      context.fillStyle = color("--paper");
      context.beginPath();
      context.arc(right, end.at, 6, 0, Math.PI * 2);
      context.fill();
      context.fillStyle = color("--engine-" + end.line.id);
      context.beginPath();
      context.arc(right, end.at, 4, 0, Math.PI * 2);
      context.fill();
      if (Math.abs(end.label - end.at) > 1) {
        context.strokeStyle = color("--line-strong");
        context.lineWidth = 1;
        context.beginPath();
        context.moveTo(right + 6, end.at);
        context.lineTo(right + 11, end.label);
        context.stroke();
      }
      context.fillStyle = color("--ink");
      context.font = nameFont;
      context.fillText(end.line.name, right + 14, end.label);
      const offset = context.measureText(end.line.name + " ").width;
      context.font = valueFont;
      context.fillText(dollars(end.line.cost(last)), right + 14 + offset, end.label);
    }

    // The reading under the pointer.
    if (hover === null) return;
    const at = Math.round(x(hover)) + 0.5;
    context.strokeStyle = color("--sub");
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(at, top);
    context.lineTo(at, bottom);
    context.stroke();
    for (const line of lines) {
      const level = y(line.cost(10 ** hover));
      context.fillStyle = color("--paper");
      context.beginPath();
      context.arc(at, level, 6, 0, Math.PI * 2);
      context.fill();
      context.fillStyle = color("--engine-" + line.id);
      context.beginPath();
      context.arc(at, level, 4, 0, Math.PI * 2);
      context.fill();
    }
  }

  function showTip() {
    if (hover === null || !geometry) {
      tip.hidden = true;
      return;
    }
    const volume = 10 ** hover;
    const title = document.createElement("strong");
    title.textContent = searches(volume) + " cold searches a month";
    const rows = [...geometry.lines]
      .sort((a, b) => b.cost(volume) - a.cost(volume))
      .map((line) => {
        const row = document.createElement("span");
        row.className = "cost-tip-row";
        row.dataset.engine = line.id;
        const swatch = document.createElement("span");
        swatch.className = "swatch";
        const name = document.createElement("span");
        name.textContent = line.name;
        const value = document.createElement("span");
        value.className = "cost-tip-value";
        value.textContent = dollars(line.cost(volume));
        row.append(swatch, name, value);
        return row;
      });
    tip.replaceChildren(title, ...rows);
    tip.hidden = false;
    const at = geometry.x(hover);
    const room = canvas.getBoundingClientRect().width;
    const size = tip.getBoundingClientRect().width;
    tip.style.left = Math.max(0, at + 14 + size > room ? at - 14 - size : at + 14) + "px";
    tip.style.top = geometry.top + 6 + "px";
  }

  function point(event) {
    if (!geometry) return;
    const box = canvas.getBoundingClientRect();
    const share = (event.clientX - box.left - geometry.left) / (geometry.right - geometry.left);
    hover = lowPower + (highPower - lowPower) * Math.min(1, Math.max(0, share));
    draw();
    showTip();
  }
  function leave() {
    hover = null;
    draw();
    showTip();
  }
  canvas.addEventListener("pointermove", point);
  canvas.addEventListener("pointerdown", point);
  canvas.addEventListener("pointerleave", leave);
  canvas.addEventListener("pointercancel", leave);
  new ResizeObserver(() => {
    draw();
    showTip();
  }).observe(canvas);
  return () => {
    draw();
    showTip();
  };
}
