const horizon = 0.565;

const mountainLines = [
  [
    [0, 0.35],
    [0.06, 0.3],
    [0.13, 0.39],
    [0.19, 0.3],
    [0.26, 0.13],
    [0.29, 0.19],
    [0.31, 0.17],
    [0.4, 0.36],
    [0.45, 0.31],
    [0.52, 0.42],
    [0.59, 0.37],
    [0.62, 0.29],
    [0.66, 0.33],
    [0.73, 0.19],
    [0.77, 0.26],
    [0.81, 0.19],
    [0.88, 0.36],
    [0.94, 0.24],
    [1, 0.3],
  ],
  [
    [0, 0.38],
    [0.06, 0.31],
    [0.11, 0.36],
    [0.18, 0.46],
    [0.24, 0.41],
    [0.3, 0.38],
    [0.36, 0.45],
    [0.41, 0.34],
    [0.48, 0.43],
    [0.55, 0.47],
    [0.62, 0.41],
    [0.67, 0.44],
    [0.75, 0.32],
    [0.78, 0.37],
    [0.85, 0.28],
    [0.92, 0.41],
    [1, 0.34],
  ],
  [
    [0, 0.33],
    [0.06, 0.39],
    [0.12, 0.42],
    [0.19, 0.46],
    [0.25, 0.45],
    [0.31, 0.49],
    [0.38, 0.51],
    [0.45, 0.485],
    [0.52, 0.515],
    [0.61, 0.5],
    [0.68, 0.48],
    [0.75, 0.455],
    [0.85, 0.49],
    [0.93, 0.37],
    [1, 0.4],
  ],
];
const night = {
  ridgeTones: [
    ["#42484a", "#555f61", "#717b7a", "#969b91"],
    ["#303c3e", "#435254", "#5b6d6c", "#7a8a80"],
    ["#283537", "#334446", "#43595a", "#566c69"],
  ],
  waterTones: ["#2b3638", "#374849", "#435b5c", "#567473", "#719897"],
  goldTones: ["#755039", "#99623e", "#c5834d", "#e4a262", "#f3bd79", "#ffce85"],
  shore: ["#95846a", "#3e7378"],
  pier: ["#adb4a3", "#7b8e86", "#526764"],
  glow: ["#825c3e", "#463d35"],
  haze: ["#58483c", "#383735"],
  sky: ["#7d8580", "#455359"],
  forest: ["#5c6f69", "#364948"],
  pines: ["#8c9a8c", "#52615b"],
  sails: ["#f5bd82", "#eab2b2", "#9fe0ce"],
  hull: "#d3dccc",
};

const day = {
  ridgeTones: [
    ["#c5cdca", "#aab9b4", "#8a9e98", "#778e84"],
    ["#b1c0be", "#99b0aa", "#809d96", "#64877e"],
    ["#9aafa7", "#7e9992", "#64877e", "#496f68"],
  ],
  waterTones: ["#dce8e3", "#c6dbd5", "#a0c2ba", "#79a59d", "#5c9187"],
  goldTones: ["#efdabc", "#eac9a0", "#dfaf71", "#d09852", "#bc813a", "#a5672a"],
  shore: ["#a98756", "#68958a"],
  pier: ["#486c60", "#668477", "#91a397"],
  glow: ["#d8bb90", "#ebdac2"],
  haze: ["#d8cbba", "#e2ded3"],
  sky: ["#99aaa4", "#ced8d3"],
  forest: ["#658174", "#91a597"],
  pines: ["#3f675a", "#6e8a7b"],
  sails: ["#9d551b", "#9d4053", "#086859"],
  hull: "#314e45",
};

const boats = [
  { start: 0.72, period: 95, depth: 0.72, scale: 0.82 },
  { start: 0.47, period: 79, depth: 0.81, scale: 1.05 },
  { start: 0.24, period: 68, depth: 0.94, scale: 1.35 },
];

// Rows share a mast column. The open jib and shaded mainsail stay distinct
// even at the small character size of the farthest boat.
const sailRows = [
  "     |>",
  "    /|\\",
  "   /:| \\",
  "  /::|  \\",
  " /___|___\\",
];
const hullRow = " \\_______/";

const strokes = (glyphs, noise) => glyphs[Math.floor(noise * glyphs.length)];
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

function grain(x, y, seed = 0) {
  let bits =
    Math.imul(x + seed * 41, 0x27d4eb2d) ^ Math.imul(y + seed * 71, 0x165667b1);
  bits = Math.imul(bits ^ (bits >>> 15), 0x85ebca6b);
  return ((bits ^ (bits >>> 13)) >>> 0) / 4294967296;
}

function profile(points, x) {
  let i = 1;
  while (i < points.length - 1 && x > points[i][0]) i++;
  const [a, b] = [points[i - 1], points[i]];
  return a[1] + ((b[1] - a[1]) * (x - a[0])) / (b[0] - a[0]);
}

function shore(x) {
  const left = Math.max(0, (0.31 - x) / 0.31);
  const right = Math.max(0, (x - 0.71) / 0.29);
  return (
    horizon +
    0.15 * left * left +
    0.124 * right * right +
    0.004 * Math.sin(32 * x)
  );
}

function makeScene(canvas) {
  const background = getComputedStyle(canvas).backgroundColor;
  const colors = document.documentElement.dataset.theme === "light" ? day : night;
  const { ridgeTones, waterTones, goldTones } = colors;
  const width = Math.max(1, canvas.clientWidth);
  const height = Math.max(1, canvas.clientHeight);
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  // Sample enough rows to keep the sun and silhouette legible in a short strip.
  const aspect = width / height;
  const panorama = clamp((aspect - 2.4) / 3, 0, 1);
  const fontSize = clamp(Math.min(width / 99, height / 24), 5.7, 11.8);
  const sun = {
    x: 0.535,
    y: 0.283 + 0.008 * panorama,
    radius: 0.152 + 0.035 * panorama,
  };
  const columns = Math.ceil(width / (fontSize * 0.603));
  const rows = Math.ceil(height / (fontSize * 0.94));
  const cellWidth = width / columns;
  const cellHeight = height / rows;
  const font = `500 ${fontSize}px ui-monospace, "SFMono-Regular", Consolas, "Liberation Mono", monospace`;

  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  const terrain = document.createElement("canvas");
  terrain.width = canvas.width;
  terrain.height = canvas.height;
  const ctx = canvas.getContext("2d", { alpha: false });
  const land = terrain.getContext("2d", { alpha: false });
  if (!ctx || !land) return null;
  for (const surface of [land, ctx]) {
    surface.setTransform(
      canvas.width / width,
      0,
      0,
      canvas.height / height,
      0,
      0,
    );
    surface.font = font;
    surface.textBaseline = "middle";
  }
  land.fillStyle = background;
  land.fillRect(0, 0, width, height);

  const draw = (surface, column, row, glyph, color) => {
    surface.fillStyle = color;
    surface.fillText(glyph, column * cellWidth, (row + 0.51) * cellHeight);
  };
  const hills = Array.from({ length: columns }, (_, col) => {
    const x = (col + 0.5) / columns;
    return mountainLines.map(
      (points, i) =>
        profile(points, x) +
        0.006 * Math.sin(x * (90 + 13 * i)) +
        0.003 * Math.sin(x * (241 + 7 * i)) +
        panorama *
          (0.023 - 0.006 * i) *
          (Math.sin(x * 104 + i) + 0.52 * Math.sin(x * 162 - i)),
    );
  });
  const banks = hills.map((_, col) => shore((col + 0.5) / columns));
  const spires = new Map();
  // Basalt-like ribs on the far shore draw the arriving lines into upright columns.
  const pitch = Math.max(3, Math.round(columns * 0.021));
  for (let col = Math.floor(columns * 0.724); col < columns * 0.902; col++) {
    const offset = col - Math.floor(columns * 0.724);
    const pier = Math.floor(offset / pitch);
    const side = offset % pitch;
    if (side === pitch - 1) continue;
    const top =
      horizon -
      0.043 -
      0.092 * Math.sin((pier + 0.7) * 0.36) ** 2 -
      0.019 * grain(pier, 1, 19);
    spires.set(col, { top, side, pitch });
  }

  for (let col = 0; col < columns; col++) {
    const x = (col + 0.5) / columns;
    for (let row = 0; row < rows; row++) {
      const y = (row + 0.5) / rows;
      const n = grain(col, row, 3);
      if (y > banks[col]) continue;
      if (banks[col] - y < 0.7 / rows && n > 0.16) {
        draw(
          land,
          col,
          row,
          n > 0.7 ? "=" : "-",
          colors.shore[x > 0.38 && x < 0.58 ? 0 : 1],
        );
        continue;
      }
      const ribs = spires.get(col);
      if (ribs && y > ribs.top && y < banks[col] - 0.002) {
        const edge = y < ribs.top + 1 / rows;
        const seam = ribs.side === 0;
        const glyph = edge ? (seam ? "+" : "=") : seam ? "|" : ":";
        draw(
          land,
          col,
          row,
          glyph,
          colors.pier[edge ? 0 : seam ? 1 : 2],
        );
        continue;
      }

      let layer = 2;
      while (layer >= 0 && y < hills[col][layer]) layer--;
      if (layer >= 0) {
        const top = hills[col][layer];
        const next = hills[Math.min(col + 1, columns - 1)][layer];
        const depth = y - top;
        const face = next > top ? 0 : 1;
        const fold = Math.sin(x * (75 + 12 * layer) + depth * (29 + 8 * layer));
        const tone = clamp(
          Math.floor(0.7 + face * 0.77 + fold * 0.63 + n * 1.02 - depth * 3.2),
          0,
          3,
        );
        const line = depth < 0.72 / rows;
        const glyphs = layer === 2 ? ":;i/|x" : face ? ":i/+=#" : ".:;\\|x";
        const edge = next > top ? "\\" : "/";
        const glyph = line ? edge : strokes(glyphs, n);
        draw(
          land,
          col,
          row,
          glyph,
          ridgeTones[layer][line ? Math.min(3, tone + 1) : tone],
        );
        continue;
      }

      const dx = ((x - sun.x) * width) / height;
      const dy = y - sun.y;
      const radius = Math.hypot(dx, dy) / sun.radius;
      if (radius < 1) {
        const band = (y - sun.y) / sun.radius;
        const slat = band > 0.23 && row % 3 === 1;
        const tone = clamp(
          Math.floor(4.3 - band * 1.55 - radius * 0.65 + n * 0.66),
          0,
          5,
        );
        draw(
          land,
          col,
          row,
          slat ? "-" : strokes("=+#@%%", n),
          goldTones[slat ? Math.max(1, tone - 2) : tone],
        );
      } else if (radius < 1.63 && n > 0.56 + (0.4 * (radius - 1)) / 0.63) {
        draw(
          land,
          col,
          row,
          strokes("..:-", n),
          colors.glow[radius < 1.2 ? 0 : 1],
        );
      } else {
        const haze = Math.sin(x * 22 + y * 10) + Math.sin(x * 31 - y * 18);
        if (haze > 1.29 && y > 0.09 && y < 0.39 && n > 0.52) {
          draw(
            land,
            col,
            row,
            strokes("..--~", n),
            colors.haze[haze > 1.7 ? 0 : 1],
          );
        } else if (n > 0.977 && y < 0.38) {
          draw(
            land,
            col,
            row,
            n > 0.998 ? "+" : ".",
            colors.sky[n > 0.998 ? 0 : 1],
          );
        }
      }
    }
  }

  // Evergreen contours interrupt the near ridges at three scales.
  const forest = [];
  for (let i = 0; i < Math.round(columns * 0.43); i++) {
    const x = grain(i, 8, 4);
    const size = Math.max(
      2,
      Math.round(
        rows *
          (0.032 + 0.07 * Math.abs(2 * x - 1)) *
          (0.6 + grain(i, 10, 4) * 0.8),
      ),
    );
    forest.push({ col: Math.floor(x * columns), size, n: grain(i, 13, 4) });
  }
  forest.sort((a, b) => a.size - b.size);
  for (const { col, size, n } of forest) {
    const ground = Math.floor(rows * (hills[col][2] + 0.027 + n * 0.026));
    for (let j = 0; j < size; j++) {
      const row = ground - size + j;
      const extent = Math.floor(j * 0.36);
      for (let k = -extent; k <= extent; k++) {
        const c = col + k;
        if (
          c < 0 ||
          c >= columns ||
          row / rows > banks[c] ||
          (spires.has(c) && row / rows > spires.get(c).top)
        )
          continue;
        const glyph = j === 0 ? "^" : k < 0 ? "/" : k > 0 ? "\\" : "|";
        draw(land, c, row, glyph, colors.forest[k <= 0 ? 0 : 1]);
      }
    }
  }

  // In the shallower panorama, nearer trees at the margins establish scale.
  if (panorama > 0) {
    const nearTrees = [
      [0.016, 0.34],
      [0.046, 0.24],
      [0.084, 0.18],
      [0.956, 0.23],
      [0.99, 0.32],
    ];
    for (const [x, relativeHeight] of nearTrees) {
      const center = Math.floor(x * columns);
      const base = Math.floor(banks[center] * rows) - 1;
      const tall = Math.max(4, Math.round(relativeHeight * rows));
      for (let j = 0; j < tall; j++) {
        const row = base - tall + j + 1;
        const tip = j === 0;
        const trunk = j === tall - 1;
        const half = trunk
          ? 0
          : Math.floor(j * 0.48) - (j > 3 && j % 3 === 0 ? 1 : 0);
        for (let k = -half; k <= half; k++) {
          const col = center + k;
          if (col < 0 || col >= columns) continue;
          land.fillStyle = background;
          land.fillRect(
            col * cellWidth,
            row * cellHeight,
            cellWidth,
            cellHeight,
          );
          const glyph = tip ? "^" : k < 0 ? "/" : k > 0 ? "\\" : "|";
          draw(land, col, row, glyph, colors.pines[tip || k < 0 ? 0 : 1]);
        }
      }
    }
  }

  const water = [];
  for (let row = 0; row < rows; row++) {
    const y = (row + 0.5) / rows;
    if (y < horizon - 0.008) continue;
    const depth = clamp((y - horizon) / (1 - horizon), 0, 1);
    const left = clamp(
      0.31 - Math.sqrt(Math.max(0, (y - horizon) / 0.15)) * 0.31,
      0,
      0.31,
    );
    const rowGrain = grain(row, 22);
    for (
      let col = Math.max(0, Math.floor(columns * left) - 3);
      col < columns;
      col++
    ) {
      const x = (col + 0.5) / columns;
      if (y <= banks[col]) continue;
      const n = grain(col, row, 9);
      const reflectionWidth = (0.05 + depth * 0.25) / aspect;
      const band = Math.exp(-(((x - sun.x) / reflectionWidth) ** 2));
      water.push({ col, row, x, depth, n, band, rowGrain });
    }
  }

  return (seconds) => {
    ctx.drawImage(terrain, 0, 0, width, height);
    for (const { col, row, x, depth, n, band, rowGrain } of water) {
      const phase =
        x * (104 - 68 * depth) +
        rowGrain * 24 +
        0.78 * seconds * (depth + 0.35);
      const wave =
        0.62 * Math.cos(phase) +
        0.38 * Math.cos(phase * 0.57 - row * 1.8 + seconds * 0.17);
      if (band > 0.25 && wave + band * 0.92 + n * 0.42 > 0.96) {
        const strength = clamp(
          Math.floor(1 + band * 2 + wave * 1.5 - depth),
          0,
          5,
        );
        draw(ctx, col, row, strokes("---~=+", n), goldTones[strength]);
      } else if (wave + n * 0.54 > 0.1) {
        const strength = clamp(
          Math.floor(1.2 + wave * 2.5 + rowGrain * 0.63 - depth * 0.38),
          0,
          4,
        );
        draw(
          ctx,
          col,
          row,
          strokes(".:----=~", n * 0.55 + 0.45 * clamp(wave, 0, 0.99)),
          waterTones[strength],
        );
      }
    }

    // Two fixed marks give the boats a course and the viewer a sense of speed.
    for (const x of [0.16, 0.84]) {
      const col = Math.floor(columns * x);
      const row = Math.floor(rows * 0.86);
      draw(ctx, col, row - 1, "|", colors.hull);
      draw(ctx, col + 1, row - 1, ">", goldTones[4]);
      draw(ctx, col, row, "o", goldTones[5]);
    }

    ctx.save();
    boats.forEach(({ start, period, depth, scale }, index) => {
      const size = fontSize * scale;
      const line = size * 0.88;
      ctx.font = `bold ${size}px ui-monospace, Consolas, monospace`;
      const letter = ctx.measureText("M").width;
      const spriteWidth = hullRow.length * letter;
      const courseWidth = width + 2 * spriteWidth;
      const x = ((start + seconds / period) % 1) * courseWidth - spriteWidth;
      const y = depth * height + Math.sin(seconds * 1.2 + index) * line * 0.12;
      ctx.fillStyle = waterTones[3];
      ctx.fillText(Math.sin(seconds * 2 + index) > 0 ? "~  ~=" : " ~ -~", x - 4 * letter, y + line * 0.28);
      ctx.fillStyle = colors.sails[index];
      sailRows.forEach((text, row) => ctx.fillText(text, x, y - (sailRows.length - row) * line));
      ctx.fillStyle = colors.hull;
      ctx.fillText(hullRow, x, y);
    });
    ctx.restore();
  };
}

/** Mount the ASCII landscape and its optional playback button. Returns a cleanup function. */
export function mountLake(canvas, button) {
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let paused = motion.matches;
  let visible = true;
  let time = 0;
  let prior = null;
  let frame = 0;
  let paint = null;
  let renderedSize = "";

  function updateButton() {
    if (!button) return;
    const action = paused ? "Play animation" : "Pause animation";
    button.setAttribute("aria-label", action);
    button.title = action;
    button.dataset.playing = String(!paused);
    const label = button.querySelector("[data-playback-label]");
    if (label) label.textContent = paused ? "Play" : "Pause";
    else if (!button.childElementCount)
      button.textContent = paused ? "Play" : "Pause";
    button.hidden = !paint;
  }
  function tick(now) {
    frame = 0;
    if (paused || !visible || document.hidden || !paint) return;
    if (prior === null) prior = now;
    if (now - prior >= 100) {
      time += Math.min(now - prior, 225) / 1000;
      prior = now;
      paint(time);
    }
    frame = requestAnimationFrame(tick);
  }
  function sync() {
    cancelAnimationFrame(frame);
    frame = 0;
    prior = null;
    if (!paused && visible && !document.hidden && paint)
      frame = requestAnimationFrame(tick);
  }
  function resize() {
    if (!canvas.clientWidth || !canvas.clientHeight) return;
    const size = [
      canvas.clientWidth,
      canvas.clientHeight,
      window.devicePixelRatio,
      document.documentElement.dataset.theme,
    ].join("/");
    if (size === renderedSize) return;
    renderedSize = size;
    paint = makeScene(canvas);
    updateButton();
    if (paint) paint(time);
    sync();
  }
  function toggle() {
    paused = !paused;
    updateButton();
    sync();
  }
  function preference() {
    paused = motion.matches;
    updateButton();
    sync();
  }

  const resizeObserver = new ResizeObserver(resize);
  const visibilityObserver = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    sync();
  });
  const themeObserver = new MutationObserver(resize);
  themeObserver.observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
  resizeObserver.observe(canvas);
  visibilityObserver.observe(canvas);
  motion.addEventListener("change", preference);
  document.addEventListener("visibilitychange", sync);
  window.addEventListener("resize", resize);
  button?.addEventListener("click", toggle);
  updateButton();
  resize();

  return () => {
    cancelAnimationFrame(frame);
    resizeObserver.disconnect();
    themeObserver.disconnect();
    visibilityObserver.disconnect();
    motion.removeEventListener("change", preference);
    document.removeEventListener("visibilitychange", sync);
    window.removeEventListener("resize", resize);
    button?.removeEventListener("click", toggle);
  };
}
