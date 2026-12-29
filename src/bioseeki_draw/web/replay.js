// A playback copy of a completed figure. The downloaded SVG and PPT never pass through this player.
const NS = "http://www.w3.org/2000/svg";
const shapes = "path,rect,line,polyline,polygon,circle,ellipse,text,use";
const tags = new Set(
  (
    "svg g defs title desc tspan marker linearGradient radialGradient stop symbol " +
    shapes.replaceAll(",", " ")
  ).split(" "),
);
const attributes = new Set(
  (
    "xmlns version viewBox preserveAspectRatio width height x y x1 y1 x2 y2 cx cy r rx ry d points transform " +
    "fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-linecap stroke-linejoin stroke-miterlimit stroke-dasharray stroke-dashoffset " +
    "opacity color font-family font-size font-weight font-style text-anchor letter-spacing word-spacing dominant-baseline alignment-baseline " +
    "dx dy rotate textLength lengthAdjust pathLength visibility display vector-effect shape-rendering paint-order direction xml:space " +
    "marker-start marker-mid marker-end markerUnits markerWidth markerHeight refX refY orient gradientUnits gradientTransform spreadMethod " +
    "fx fy fr offset stop-color stop-opacity"
  ).split(" "),
);
const styles = new Set(
  (
    "fill fill-opacity fill-rule stroke stroke-opacity stroke-width stroke-linecap stroke-linejoin stroke-miterlimit " +
    "stroke-dasharray stroke-dashoffset opacity color font-family font-size font-style font-weight text-anchor letter-spacing word-spacing " +
    "dominant-baseline alignment-baseline marker-start marker-mid marker-end stop-color stop-opacity display visibility"
  ).split(" "),
);

function svgNode(tag, attrs = {}) {
  const el = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  return el;
}

// Only simple, self-contained geometry enters the live DOM. Other SVG features can
// still be replayed from an inert <img>, including dense traces with thousands of paths.
function copyGeometry(text) {
  if (text.length > 450000 || /<!DOCTYPE|<!ENTITY/i.test(text)) return null;
  const source = new DOMParser().parseFromString(text, "image/svg+xml").documentElement;
  if (source.namespaceURI !== NS || source.localName !== "svg" || source.querySelectorAll("*").length > 160)
    return null;
  const ids = new Map(),
    prefix = "fig-" + crypto.randomUUID() + "-";
  for (const node of source.querySelectorAll("[id]")) {
    if (ids.has(node.id)) return null;
    ids.set(node.id, prefix + ids.size);
  }
  function valueFor(name, value) {
    const ref = /^url\(\s*['"]?#([\w.:-]+)['"]?\s*\)$/i.exec(value.trim());
    if (ref)
      return ids.has(ref[1]) && ["fill", "stroke", "marker-start", "marker-mid", "marker-end"].includes(name)
        ? "url(#" + ids.get(ref[1]) + ")"
        : null;
    if (!attributes.has(name) || /[\\;{}<>]|url\s*\(|var\s*\(|\/\*/i.test(value)) return null;
    if (
      ["fill", "stroke", "color", "stop-color"].includes(name) &&
      !["none", "inherit", "currentcolor", "context-fill", "context-stroke"].includes(value.toLowerCase()) &&
      !CSS.supports("color", value)
    )
      return null;
    return value;
  }
  function copy(el) {
    if (el.namespaceURI !== NS || !tags.has(el.localName) || (el !== source && el.localName === "svg"))
      return null;
    const clean = svgNode(el.localName);
    for (const attr of el.attributes) {
      if (
        attr.namespaceURI === "http://www.w3.org/2000/xmlns/" ||
        attr.name === "role" ||
        /^(aria-|data-)/.test(attr.name)
      )
        continue;
      if (attr.name === "id") {
        if (ids.has(attr.value)) clean.id = ids.get(attr.value);
        continue;
      }
      if (attr.name === "href" || attr.name === "xlink:href") {
        if (
          !["use", "linearGradient", "radialGradient"].includes(el.localName) ||
          !attr.value.startsWith("#") ||
          !ids.has(attr.value.slice(1))
        )
          return null;
        clean.setAttribute("href", "#" + ids.get(attr.value.slice(1)));
        continue;
      }
      if (attr.name === "style") {
        // Only presentation properties are needed; preserve their priority over XML attributes.
        for (const rule of attr.value
          .split(";")
          .map((s) => s.trim())
          .filter(Boolean)) {
          const colon = rule.indexOf(":"),
            name = rule.slice(0, colon).trim();
          if (colon < 1 || !styles.has(name)) return null;
          const value = valueFor(name, rule.slice(colon + 1).trim());
          if (value === null) return null;
          clean.style.setProperty(name, value);
        }
        continue;
      }
      const value = valueFor(attr.name, attr.value);
      if (value === null) return null;
      if (attr.name === "xml:space")
        clean.setAttributeNS("http://www.w3.org/XML/1998/namespace", attr.name, attr.value);
      else clean.setAttribute(attr.name, value);
    }
    for (const child of el.childNodes) {
      if (child.nodeType === 1) {
        const result = copy(child);
        if (!result) return null;
        clean.append(result);
      } else if (child.nodeType === 3 || child.nodeType === 4)
        clean.append(document.createTextNode(child.textContent));
    }
    return clean;
  }
  return copy(source);
}

const clamp = (n) => Math.max(0, Math.min(1, n));
const ease = (t) => t * t * (3 - 2 * t);
const mix = (a, b, t) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
const distance = (a, b) => Math.hypot(b.x - a.x, b.y - a.y);

function singleLine(data) {
  // A single open line has no fill area even if the SVG leaves fill at its black default.
  const tokens = data.match(/[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:e[-+]?\d+)?|[a-z]/gi) || [];
  return (
    /^[Mm]$/.test(tokens[0]) &&
    ((tokens.length === 6 && /^[Ll]$/.test(tokens[3])) || (tokens.length === 5 && /^[HhVv]$/.test(tokens[3])))
  );
}

// A dash animation restarts at every moveto. Give disconnected solid pen
// strokes their own turns, so distant parts don't appear ahead of the cursor.
function separatePenStrokes(art) {
  let added = 0;
  for (const path of art.querySelectorAll("path")) {
    const data = path.getAttribute("d")?.trim() || "";
    if (
      path.closest("defs,marker,symbol") ||
      path.hasAttribute("pathLength") ||
      !data.startsWith("M") ||
      data.includes("m") ||
      data.indexOf("M", 1) < 0
    )
      continue;
    const style = getComputedStyle(path);
    if (
      style.stroke === "none" ||
      style.strokeDasharray !== "none" ||
      style.opacity !== "1" ||
      [style.markerStart, style.markerMid, style.markerEnd].some((v) => v && v !== "none")
    )
      continue;
    const parts = data.match(/M[^M]*/g);
    if (added + parts.length > 160 || (style.fill !== "none" && !parts.every(singleLine))) continue;
    const group = svgNode("g");
    if (path.id) group.id = path.id;
    for (const part of parts) {
      const segment = path.cloneNode(false);
      segment.removeAttribute("id");
      segment.setAttribute("d", part);
      group.append(segment);
    }
    path.replaceWith(group);
    added += parts.length - 1;
  }
}

function geometrySteps(art, view) {
  const steps = [];
  separatePenStrokes(art);
  const inverse = art.getScreenCTM().inverse();
  const defs = svgNode("defs");
  // Each simultaneously painted fill needs its own clip rectangle.
  const wipes = [0, 1].map(() => {
    const clip = svgNode("clipPath", {
      id: "reveal-" + crypto.randomUUID(),
      clipPathUnits: "objectBoundingBox",
    });
    const rect = svgNode("rect", { x: -0.15, y: -0.2, height: 1.4 });
    clip.append(rect);
    defs.append(clip);
    return { id: clip.id, rect };
  });
  art.prepend(defs);
  for (const node of art.querySelectorAll(shapes)) {
    if (node.closest("defs,marker,symbol") || !node.getClientRects().length) continue;
    const style = getComputedStyle(node);
    if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) continue;
    const box = node.getBBox(),
      matrix = inverse.multiply(node.getScreenCTM());
    const point = (x, y) => new DOMPoint(x, y).matrixTransform(matrix);
    if (!box.width && !box.height) continue;
    const left = point(box.x, box.y),
      right = point(box.x + box.width, box.y + box.height);
    const corners = [left, right, point(box.x, box.y + box.height), point(box.x + box.width, box.y)];
    const radius = style.stroke === "none" ? 0 : (parseFloat(style.strokeWidth) || 0) / 2;
    const strokeX = radius * Math.hypot(matrix.a, matrix.c),
      strokeY = radius * Math.hypot(matrix.b, matrix.d);
    const bounds = {
      left: Math.min(...corners.map((p) => p.x)) - strokeX,
      right: Math.max(...corners.map((p) => p.x)) + strokeX,
      top: Math.min(...corners.map((p) => p.y)) - strokeY,
      bottom: Math.max(...corners.map((p) => p.y)) + strokeY,
    };
    if (
      !steps.length &&
      node.localName === "rect" &&
      left.x <= view.x + 0.01 * view.width &&
      left.y <= view.y + 0.01 * view.height &&
      right.x >= view.x + 0.99 * view.width &&
      right.y >= view.y + 0.99 * view.height
    )
      continue;
    const stroke =
      style.stroke !== "none" &&
      (style.fill === "none" ||
        node.localName === "line" ||
        (node.localName === "path" &&
          (!box.width || !box.height || singleLine(node.getAttribute("d") || "")))) &&
      style.strokeDasharray === "none" &&
      typeof node.getTotalLength === "function";
    const length = stroke ? node.getTotalLength() : 0;
    const dash = node.pathLength?.baseVal.value || length;
    const initialStyle = node.getAttribute("style") || "";
    function restoreStyle() {
      node.setAttribute("style", initialStyle);
    }
    const y = box.y + box.height * (node.localName === "text" ? 0.72 : 0.52);
    function at(f) {
      if (length > 0) {
        const position = node.getPointAtLength(length * f);
        return point(position.x, position.y);
      }
      return point(box.x + box.width * f, y);
    }
    steps.push({
      bounds,
      start: at(0),
      end: at(1),
      at,
      reset() {
        restoreStyle();
        node.style.visibility = "hidden";
        node.removeAttribute("clip-path");
      },
      paint(f, lane) {
        if (node.style.visibility === "hidden") restoreStyle();
        if (length) {
          if (f >= 1) restoreStyle();
          else {
            node.style.markerEnd = "none";
            node.style.strokeDasharray = dash + " " + dash;
            node.style.strokeDashoffset = dash * (1 - f);
          }
        } else if (f >= 1) node.removeAttribute("clip-path");
        else if (box.width && box.height) {
          const wipe = wipes[lane];
          wipe.rect.setAttribute("width", 1.3 * f);
          node.setAttribute("clip-path", "url(#" + wipe.id + ")");
        }
      },
    });
  }
  return steps;
}

function makeCanvas(width, height) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

// Split the source at gaps between ink. Each patch shows the original pixels in
// their original order, even when one traced colour path spans the entire paper.
function inkRegions(image) {
  const scale = 128 / Math.max(image.naturalWidth, image.naturalHeight);
  const w = Math.max(1, Math.round(image.naturalWidth * scale)),
    h = Math.max(1, Math.round(image.naturalHeight * scale));
  const scan = makeCanvas(w, h),
    ctx = scan.getContext("2d", { willReadFrequently: true });
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(image, 0, 0, w, h);
  const pixels = ctx.getImageData(0, 0, w, h).data;
  const corners = [0, w - 1, (h - 1) * w, h * w - 1];
  const paper = [0, 1, 2].map((k) => corners.map((p) => pixels[4 * p + k]).sort((a, b) => a - b)[1]);
  const ink = new Uint8Array(w * h);
  for (let i = 0; i < ink.length; i++)
    ink[i] = paper.some((v, k) => Math.abs(v - pixels[4 * i + k]) > 17) ? 1 : 0;
  const boxes = [];
  function split(x, y, width, height, depth) {
    const cols = new Array(width).fill(0),
      rows = new Array(height).fill(0);
    let total = 0,
      sumX = 0,
      sumY = 0;
    for (let j = 0; j < height; j++)
      for (let i = 0; i < width; i++)
        if (ink[(y + j) * w + x + i]) {
          cols[i]++;
          rows[j]++;
          total++;
          sumX += i + 0.5;
          sumY += j + 0.5;
        }
    function keepRegion() {
      boxes.push({
        x: x / w,
        y: y / h,
        w: width / w,
        h: height / h,
        ink: total,
        cx: (x + (total ? sumX / total : width / 2)) / w,
        cy: (y + (total ? sumY / total : height / 2)) / h,
        // A patch may have white margins much wider than its actual content.
        left: (x + cols.findIndex(Boolean)) / w,
        right: (x + cols.findLastIndex(Boolean) + 1) / w,
        top: (y + rows.findIndex(Boolean)) / h,
        bottom: (y + rows.findLastIndex(Boolean) + 1) / h,
      });
    }
    if (!total || depth >= 5 || (width <= w * 0.32 && height <= h * 0.26) || width * height < w * h * 0.018) {
      keepRegion();
      return;
    }
    let best = null;
    for (const [axis, counts, extent] of [
      ["x", cols, w],
      ["y", rows, h],
    ]) {
      let before = 0;
      for (let i = 1; i < counts.length; i++) {
        before += counts[i - 1];
        const pos = i / counts.length;
        if (pos < 0.2 || pos > 0.8 || before === 0 || before === total) continue;
        const valley = (counts[i] + counts[i - 1]) / (2 * (axis === "x" ? height : width));
        const cost = valley * 2 + Math.abs(0.5 - pos) * 0.22 - (counts.length / extent) * 0.14;
        if (!best || cost < best.cost) best = { axis, i, cost };
      }
    }
    if (!best) {
      keepRegion();
      return;
    }
    const i = best.i;
    if (best.axis === "x") {
      split(x, y, i, height, depth + 1);
      split(x + i, y, width - i, height, depth + 1);
    } else {
      split(x, y, width, i, depth + 1);
      split(x, y + i, width, height - i, depth + 1);
    }
  }
  // Keep a distinct heading in one sweep. Otherwise the image partitioner
  // can split a single line of type into thin horizontal strips.
  let first = -1,
    left = w,
    right = 0,
    bodyY = 0;
  for (let y = 0; y < Math.min(h - 1, h * 0.19); y++) {
    const row = ink.subarray(y * w, (y + 1) * w),
      start = row.indexOf(1);
    if (start >= 0) {
      if (first < 0) first = y;
      left = Math.min(left, start);
      right = Math.max(right, row.lastIndexOf(1));
    } else if (first >= 0 && !ink.subarray((y + 1) * w, (y + 2) * w).includes(1)) {
      if (first < h * 0.1 && y - first >= 2 && right - left > w * 0.33) bodyY = y + 1;
      break;
    }
  }
  if (bodyY) {
    split(0, 0, w, bodyY, 5);
    boxes[0].solo = true;
  }
  split(0, bodyY, w, h - bodyY, 0);
  return boxes;
}

async function imageSteps(art, image, view, signal) {
  const boxes = inkRegions(image);
  // Rasterize once at display resolution. Repainting a clip must not re-rasterize
  // thousands of underlying paths on every frame. The still view stays vector.
  const area = art.getBoundingClientRect(),
    dpr = Math.min(2, devicePixelRatio || 1);
  const scale = Math.min(
    (Math.max(1, area.width) * dpr) / view.width,
    (Math.max(1, area.height) * dpr) / view.height,
    2200 / Math.max(view.width, view.height),
  );
  const raster = makeCanvas(
    Math.max(1, Math.round(view.width * scale)),
    Math.max(1, Math.round(view.height * scale)),
  );
  raster.getContext("2d").drawImage(image, 0, 0, raster.width, raster.height);
  const bitmap = await new Promise((resolve) => raster.toBlob(resolve, "image/png"));
  signal.throwIfAborted();
  if (!bitmap) throw Error("bitmap-unavailable");
  const url = URL.createObjectURL(bitmap);
  signal.addEventListener("abort", () => URL.revokeObjectURL(url), { once: true });
  const clip = svgNode("clipPath", { id: "regions-" + crypto.randomUUID(), clipPathUnits: "userSpaceOnUse" });
  const defs = svgNode("defs");
  defs.append(clip);
  art.append(defs);
  art.append(
    svgNode("image", {
      href: url,
      x: 0,
      y: 0,
      width: view.width,
      height: view.height,
      "clip-path": "url(#" + clip.id + ")",
    }),
  );
  const steps = [];
  for (const b of boxes) {
    const x = b.x * view.width,
      y = b.y * view.height,
      width = b.w * view.width,
      height = b.h * view.height;
    const rect = svgNode("rect", { x, y, width, height });
    clip.append(rect);
    if (!b.ink) continue;
    const bounds = {
      left: b.left * view.width,
      right: b.right * view.width,
      top: b.top * view.height,
      bottom: b.bottom * view.height,
    };
    const vertical = bounds.bottom - bounds.top > (bounds.right - bounds.left) * 1.6;
    const start = vertical
      ? { x: b.cx * view.width, y: bounds.top }
      : { x: bounds.left, y: b.cy * view.height };
    const end = vertical ? { x: start.x, y: bounds.bottom } : { x: bounds.right, y: start.y };
    const dimension = vertical ? "height" : "width",
      extent = vertical ? height : width;
    const lead = vertical ? start.y - y : start.x - x;
    const inkLength = vertical ? end.y - start.y : end.x - start.x;
    steps.push({
      start,
      end,
      bounds,
      solo: b.solo,
      at: (f) => mix(start, end, f),
      reset() {
        rect.setAttribute(dimension, "0");
      },
      paint(f) {
        rect.setAttribute(dimension, f === 1 ? extent : lead + inkLength * f);
      },
    });
  }
  return steps;
}

// Independent parts may run ahead. Overlapping artwork keeps its original
// paint order, and a feature spanning both panels waits for the two cursors.
export function planDrawingReplay(steps, view, display) {
  const diagonal = Math.hypot(view.width, view.height);
  const gapX = (38 * view.width) / Math.max(1, display.width);
  const gapY = (38 * view.height) / Math.max(1, display.height);
  function intersects(a, b, dx = 0, dy = 0) {
    return a.left < b.right + dx && b.left < a.right + dx && a.top < b.bottom + dy && b.top < a.bottom + dy;
  }
  function schedule(regions) {
    const tracks = regions ? [[], []] : [[]];
    const free = tracks.map(() => 0);
    let barrier = 0,
      occupied = 0;
    function entry(index, region) {
      const step = steps[index],
        lane = region === 1 ? 1 : 0,
        previous = tracks[lane].at(-1);
      const other = tracks[1 - lane] || [];
      const draw = 245 + Math.min(650, (1300 * distance(step.start, step.end)) / diagonal);
      let begin = region === -1 ? Math.max(...free) : Math.max(free[lane], barrier);
      if (lane === 1 && !previous) begin += 120;
      // Overlapping source layers have a mandatory order. Nearby, disjoint
      // strokes only need a free time interval, not a dependency on each other.
      for (const old of other) {
        if (old.index < index && intersects(step.bounds, old.step.bounds)) begin = Math.max(begin, old.end);
      }
      for (const old of other) {
        if (old.begin >= begin + draw) break;
        if (begin < old.end && intersects(step.bounds, old.reserved, gapX, gapY)) begin = old.end;
      }
      let from = step.start,
        travel = 0,
        reserved = step.bounds;
      if (previous && previous.end === begin && previous.region === region) {
        const p = previous.step.end,
          proposed = 95 + Math.min(230, (470 * distance(p, step.start)) / diagonal);
        const sweep = {
          left: Math.min(p.x, reserved.left),
          right: Math.max(p.x, reserved.right),
          top: Math.min(p.y, reserved.top),
          bottom: Math.max(p.y, reserved.bottom),
        };
        if (
          !other.some(
            (old) =>
              begin < old.end &&
              old.begin < begin + proposed + draw &&
              intersects(sweep, old.reserved, gapX, gapY),
          )
        ) {
          from = p;
          travel = proposed;
          reserved = sweep;
        }
      }
      return { index, step, lane, region, from, travel, draw, begin, end: begin + travel + draw, reserved };
    }
    function append(item) {
      tracks[item.lane].push(item);
      free[item.lane] = item.end;
      occupied += item.travel + item.draw;
      if (item.region === -1) barrier = item.end;
    }
    // Plan both sides in clock order so a long list of left-hand strokes
    // does not reserve the middle of the drawing before the right pen starts.
    function fillBlock(queues) {
      const next = [0, 0];
      while (next[0] < queues[0].length || next[1] < queues[1].length) {
        let earliest;
        for (let lane = 0; lane < 2; lane++) {
          const index = queues[lane][next[lane]];
          if (index === undefined) continue;
          const opposite = 1 - lane;
          let blocked = false;
          for (let j = next[opposite]; j < queues[opposite].length && queues[opposite][j] < index; j++) {
            if (intersects(steps[index].bounds, steps[queues[opposite][j]].bounds)) {
              blocked = true;
              break;
            }
          }
          if (blocked) continue;
          const candidate = entry(index, lane);
          if (
            !earliest ||
            candidate.begin < earliest.begin ||
            (candidate.begin === earliest.begin && index < earliest.index)
          )
            earliest = candidate;
        }
        append(earliest);
        next[earliest.lane]++;
      }
    }
    if (regions) {
      let block = [[], []];
      for (const [index, side] of regions.entries()) {
        if (side === -1) {
          fillBlock(block);
          block = [[], []];
          append(entry(index, -1));
        } else block[side].push(index);
      }
      fillBlock(block);
    } else {
      for (let i = 0; i < steps.length; i++) append(entry(i, 0));
    }
    const total = Math.max(...free);
    return { tracks, total, overlap: occupied - total };
  }

  const single = schedule(null);
  if (steps.length < 10 || display.width < 350) return single;
  let best = single,
    score = single.total;
  for (const horizontal of [true, false]) {
    const length = horizontal ? view.width : view.height;
    const pixels = horizontal ? display.width : display.height;
    if (pixels < 290) continue;
    const origin = horizontal ? view.x : view.y;
    for (const mid of [0.5, 0.42, 0.58]) {
      const cut = origin + length * mid;
      const counts = [0, 0];
      const regions = steps.map(({ bounds, solo }) => {
        if (solo) return -1;
        const start = horizontal ? bounds.left : bounds.top;
        const end = horizontal ? bounds.right : bounds.bottom;
        const spansPanels =
          end - start > length * 0.66 && start < cut - length * 0.12 && end > cut + length * 0.12;
        const side = spansPanels ? -1 : (start + end) / 2 <= cut ? 0 : 1;
        if (side >= 0) counts[side]++;
        return side;
      });
      if (Math.min(...counts) < 3) continue;
      const plan = schedule(regions);
      if (plan.overlap < plan.total * 0.14) continue;
      const cost = plan.total * (horizontal || view.height > view.width ? 1 : 1.04);
      if (cost < score) {
        best = plan;
        score = cost;
      }
    }
  }
  return best;
}

function drawingCursor(lane) {
  const color = lane ? "#805dae" : "#247f74";
  const tip = svgNode("g", {
    "aria-hidden": "true",
    "data-drawing-cursor": String(lane + 1),
    "pointer-events": "none",
  });
  tip.append(
    svgNode("circle", { r: 6, fill: color, opacity: 0.23 }),
    svgNode("path", {
      d: "M0 0 L4.1 17.5 L7.9 12 L13.5 18.8 L16.1 16.8 L10.6 10.4 L17.1 9.5 Z",
      fill: color,
      stroke: "#fff",
      "stroke-width": 1.35,
      "stroke-linejoin": "round",
    }),
  );
  return tip;
}

export async function createDrawingReplay(host, blob, signal, onFinish) {
  signal.throwIfAborted();
  const shadow = host.shadowRoot || host.attachShadow({ mode: "open" });
  const url = URL.createObjectURL(blob),
    image = new Image();
  image.alt = "";
  image.src = url;
  let frame = 0,
    elapsed = 0,
    last = 0,
    playing = false,
    observer = null,
    pointerScale = 1;
  let onVisibility, onMotion;
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  function dispose() {
    playing = false;
    cancelAnimationFrame(frame);
    observer?.disconnect();
    if (onVisibility) document.removeEventListener("visibilitychange", onVisibility);
    if (onMotion) motion.removeEventListener("change", onMotion);
    shadow.replaceChildren();
    URL.revokeObjectURL(url);
  }
  signal.addEventListener("abort", dispose, { once: true });
  try {
    const [, text] = await Promise.all([
      image.decode(),
      blob.size <= 450000 ? blob.text() : Promise.resolve(""),
    ]);
    signal.throwIfAborted();
    if (!image.naturalWidth || !image.naturalHeight) throw Error("empty-svg");
    const style = document.createElement("style");
    style.textContent =
      ":host{display:block;overflow:hidden;background:white;color:black;font:16px serif} .sheet{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%)} .sheet>img,.sheet>svg{position:absolute;inset:0;width:100%;height:100%;display:block} .sheet>[hidden]{display:none}";
    const sheet = document.createElement("div");
    sheet.className = "sheet";
    const geometry = text && copyGeometry(text);
    const art =
      geometry || svgNode("svg", { viewBox: "0 0 " + image.naturalWidth + " " + image.naturalHeight });
    art.dataset.replayKind = geometry ? "geometry" : "regions";
    if (!art.hasAttribute("viewBox"))
      art.setAttribute("viewBox", "0 0 " + image.naturalWidth + " " + image.naturalHeight);
    const view = art.viewBox.baseVal;
    if (!(view.width > 0 && view.height > 0)) throw Error("invalid-svg-size");
    sheet.append(image, art);
    shadow.replaceChildren(style, sheet);
    const layout = () => {
      const factor = Math.min(host.clientWidth / image.naturalWidth, host.clientHeight / image.naturalHeight);
      sheet.style.width = image.naturalWidth * factor + "px";
      sheet.style.height = image.naturalHeight * factor + "px";
      const matrix = art.getScreenCTM();
      if (matrix) pointerScale = 1 / (Math.hypot(matrix.a, matrix.b) || 1);
    };
    layout();
    observer = new ResizeObserver(layout);
    observer.observe(host);
    const steps = geometry ? geometrySteps(art, view) : await imageSteps(art, image, view, signal);
    signal.throwIfAborted();
    const tips = [];
    let plan, duration, current;
    function finish() {
      playing = false;
      cancelAnimationFrame(frame);
      frame = 0;
      image.hidden = false;
      art.setAttribute("hidden", "");
      onFinish();
    }
    function paintAt(clock) {
      for (const [lane, track] of plan.tracks.entries()) {
        while (current[lane] < track.length && clock >= track[current[lane]].end) {
          track[current[lane]++].step.paint(1, lane);
        }
        const entry = track[current[lane]],
          tip = tips[lane];
        if (!entry || clock < entry.begin) {
          tip.style.visibility = "hidden";
          continue;
        }
        const local = clock - entry.begin;
        let point;
        if (local < entry.travel) {
          point = mix(entry.from, entry.step.start, ease(local / entry.travel));
        } else {
          const progress = ease(clamp((local - entry.travel) / entry.draw));
          entry.step.paint(progress, lane);
          point = entry.step.at(progress);
        }
        tip.style.visibility = "visible";
        tip.style.opacity = entry.travel ? "1" : String(0.4 + 0.6 * clamp(local / 85));
        tip.setAttribute(
          "transform",
          "translate(" + point.x + " " + point.y + ") scale(" + pointerScale + ")",
        );
      }
    }
    function paint(time) {
      frame = 0;
      if (!playing || document.hidden || signal.aborted) return;
      if (last) elapsed += time - last;
      last = time;
      paintAt((elapsed * plan.total) / duration);
      if (elapsed >= duration) {
        finish();
        return;
      }
      frame = requestAnimationFrame(paint);
    }
    function schedule() {
      last = 0;
      if (playing && !frame && !document.hidden) frame = requestAnimationFrame(paint);
    }
    function play() {
      cancelAnimationFrame(frame);
      frame = 0;
      elapsed = 0;
      if (!steps.length) {
        finish();
        return;
      }
      steps.forEach((step) => step.reset());
      image.hidden = true;
      art.removeAttribute("hidden");
      layout();
      plan = planDrawingReplay(steps, view, sheet.getBoundingClientRect());
      const count = plan.tracks.length;
      duration = Math.min(count === 2 ? 14500 : 16500, Math.max(3000, plan.total));
      current = plan.tracks.map(() => 0);
      while (tips.length < count) {
        const tip = drawingCursor(tips.length);
        tips.push(tip);
        art.append(tip);
      }
      for (const tip of tips.slice(count)) tip.remove();
      tips.length = count;
      paintAt(0);
      playing = true;
      schedule();
    }
    onVisibility = () => {
      cancelAnimationFrame(frame);
      frame = 0;
      schedule();
    };
    onMotion = () => {
      if (motion.matches && playing) finish();
    };
    document.addEventListener("visibilitychange", onVisibility);
    motion.addEventListener("change", onMotion);
    return { play, finish };
  } catch (error) {
    if (!signal.aborted) {
      signal.removeEventListener("abort", dispose);
      dispose();
    }
    throw error;
  }
}
