const drawing_views = {
  all: { title: "全剖面", bounds: [-15.1,15.1,-.45,17.35], y: [-14.4,-10,0,10,14.4], z: [0,1.75,5.75,10.6,14.6] },
  top: { title: "甲板与顶边舱", bounds: [9.1,15.3,9.9,17.48], y: [10,12,13.1,14.4], z: [10.6,12.67,14.6,16.85] },
  side: { title: "舷侧与双壳", bounds: [12.25,15.25,1.05,15.1], y: [13.1,14.4], z: [1.75,5.75,10.6,14.6] },
  bottom: { title: "船底与双层底", bounds: [-.4,15.1,-.78,2.55], y: [0,1.2,3.6,6.8,10,13.1,14.4], z: [0,.575,1.175,1.75] },
};
const drawing_inks = {
  plate: "#205469", local: "#627e88", girder: "#317163", bone: "#974512",
  opening: "#985d3d", selected: "#b52920", grid: "#e0e9e8", callout: "#82999d",
};
const drawing_hits = new WeakMap();

function platePoints(plate) {
  const { dy = 0, dz = 0 } = state.layout.plates[plate.id] ?? {};
  return [[plate.y1 + dy, plate.z1 + dz], [plate.y2 + dy, plate.z2 + dz]];
}

function boneRoot(bone, plate) {
  const [start, end] = platePoints(plate);
  const dy = plate.id === "BG-01" ? .7 : end[0] - start[0];
  const dz = plate.id === "BG-01" ? 0 : end[1] - start[1];
  const length = Math.hypot(dy, dz);
  const offset = state.layout.bones[bone.id]?.offset ?? 0;
  return [bone.y + start[0] - plate.y1 + offset * dy / length,
    bone.z + start[1] - plate.z1 + offset * dz / length];
}

function memberView(id) {
  if (/^(HC|DK|TS|DL|WL)/.test(id)) return "top";
  if (/^(IS|SS|SF|HL|SL)/.test(id)) return "side";
  return "bottom";
}

function labelOffset(view, id) {
  if (view === "top") {
    if (/^DK/.test(id)) return [0,-20];
    if (id === "HC-01") return [-35,-3];
    if (id === "HC-02") return [32,-15];
    if (id === "TS-01") return [-42,0];
    if (/^TS/.test(id)) return [-28,22];
    if (/^DL/.test(id)) return [0,15];
    if (/^WL[56]$/.test(id)) return [-37,0];
    if (/^WL/.test(id)) return [12,-16];
    if (/^SL1[0-3]$/.test(id)) return [34,0];
    if (id === "SF-01") return [2,17];
  }
  if (view === "side") {
    if (/^IS/.test(id)) return [-89,4];
    if (/^HL/.test(id)) return [-29,0];
    if (/^SS/.test(id)) return [87,-5];
    if (/^SL/.test(id)) return [32,0];
    if (/^SF/.test(id) || id === "IB-08") return [0,13];
  }
  if (view === "bottom") {
    if (/^IB/.test(id)) return [0,-41];
    if (/^IL/.test(id)) return [0,-18];
    if (/^OB/.test(id)) return [0,40];
    if (id === "BL16") return [6,24];
    if (/^BL|^CL/.test(id)) return [0,17];
    if (/^BX/.test(id)) return [30,-12];
    if (/^GS/.test(id)) return [-30,5];
    if (/^GR/.test(id)) return [28,-12];
    if (id === "BG-01") return [12,24];
    if (id === "BG-02") return [35,16];
  }
  return null;
}

function sketch(canvas) {
  if (!state.settings || !canvas.clientWidth || !canvas.clientHeight) return;
  const { geometry, hole_girders, hole_edges } = state.settings;
  const { width, height } = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const view = state.drawing[canvas.id] || "all";
  const spec = drawing_views[view];
  const [y_min,y_max,z_min,z_max] = spec.bounds;
  const sx = (width - 84) / (y_max - y_min);
  const sz = (height - 48) / (z_max - z_min);
  const scale_y = Math.min(sx, sz * (view === "side" ? 3.35 : 1));
  const scale_z = view === "bottom" ? Math.min(sz, scale_y * 2.25) : Math.min(sz, sx);
  const left = (width - (y_max - y_min) * scale_y) / 2;
  const top = (height - (z_max - z_min) * scale_z) / 2 - 5;
  const project = ([y,z]) => [left + (y - y_min) * scale_y, top + (z_max - z) * scale_z];
  const [right,bottom] = project([y_max,z_min]);
  const inView = ([x,y]) => x >= left - 1 && x <= right + 1 && y >= top - 1 && y <= bottom + 1;
  const ink = drawing_inks;
  const line = (points, color, weight = 1, dash = []) => {
    ctx.beginPath();
    ctx.setLineDash(dash);
    ctx.strokeStyle = color;
    ctx.lineWidth = weight;
    ctx.moveTo(...points[0]);
    for (const point of points.slice(1)) ctx.lineTo(...point);
    ctx.stroke();
    ctx.setLineDash([]);
  };
  const plate_map = Object.fromEntries(geometry.plates.map((plate) => [plate.id, plate]));
  const layout_page = canvas.id === "layout-drawing";
  const selected = layout_page ? state.component : "";
  const hits = [];
  const notes = [];
  const signs = view === "all" ? [1,-1] : [1];
  const projectSide = (point, sign) => project([sign * point[0],point[1]]);
  const arc = (angle) => [geometry.b / 2 - geometry.radius * (1 - Math.sin(angle)), geometry.radius * (1 - Math.cos(angle))];
  const arcPoints = (start, end) => Array.from({ length: 33 }, (_, i) => arc(start + (end - start) * i / 32));

  ctx.save();
  ctx.beginPath();
  ctx.rect(left - 1, top - 1, right - left + 2, bottom - top + 2);
  ctx.clip();
  if (!Object.keys(state.layout.plates).length) {
    const zones = [
      ["#e9f2f5", [platePoints(plate_map["DK-01"])[0],platePoints(plate_map["DK-02"])[1],
        platePoints(plate_map["SF-01"])[1],platePoints(plate_map["SF-01"])[0],platePoints(plate_map["TS-01"])[0]]],
      ["#e9f2f0", [platePoints(plate_map["SF-01"])[0],platePoints(plate_map["SF-01"])[1],
        ...platePoints(plate_map["IB-08"]).reverse()]],
      ["#eef3eb", [[0,0],...arcPoints(0,Math.PI/2),platePoints(plate_map["IB-08"])[1],[0,plate_map["IB-01"].z1]]],
    ];
    for (const sign of signs) for (const [color, points] of zones) {
      const projected = points.map((p) => projectSide(p, sign));
      ctx.beginPath();
      ctx.moveTo(...projected[0]);
      for (const point of projected.slice(1)) ctx.lineTo(...point);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
    }
  }
  for (const z of spec.z) line([project([y_min,z]),project([y_max,z])], ink.grid);
  for (const y of spec.y) line([project([y,z_min]),project([y,z_max])], y === 0 ? ink.callout : ink.grid,1,y === 0 ? [5,4] : []);

  for (const p of geometry.plates) {
    if (state.layout.plates[p.id]?.enabled === false) continue;
    const [raw_start,end] = platePoints(p);
    const start = [Math.max(0, raw_start[0]),raw_start[1]];
    const color = p.id.startsWith("GR") ? ink.girder : p.effective ? ink.plate : ink.local;
    let paths = [[start,end]];
    if (p.id.startsWith("BG")) {
      const first = p.id === "BG-01";
      const junction = first ? end[1] : start[1];
      const angle = Math.acos(1 - junction / geometry.radius);
      paths = [first ? [start,...arcPoints(0,angle)] : [...arcPoints(angle,Math.PI/2),end]];
    }
    if (hole_girders.includes(p.id)) {
      const [lo,hi] = hole_edges.map((h) => [start[0], Math.min(start[1],end[1]) + h]);
      paths = [[start,lo],[hi,end],[lo,hi]];
    }
    for (const sign of signs) {
      const projected = paths.map((points) => points.map((point) => projectSide(point, sign)));
      projected.forEach((points, i) => {
        const hole = i === 2;
        line(points, p.id === selected ? ink.selected : hole ? ink.opening : color,
          p.id === selected ? 3.1 : hole ? 1.25 : 2.1, hole ? [4,4] : []);
        if (!hole) hits.push({ id: p.id, points });
      });
      const path = projected[0];
      const mid = Math.floor((path.length - 1) / 2);
      const fraction = p.id === "TS-01" ? .12 : .5;
      const anchor = path[mid].map((v,i) => v + (path[mid+1][i] - v) * fraction);
      if (sign === 1 && inView(anchor)) notes.push({ id: p.id, anchor, color });
    }
  }
  for (const b of geometry.bones) {
    if (!(state.layout.bones[b.id]?.enabled ?? b.default_enabled ?? true)
        || state.layout.plates[b.plate]?.enabled === false) continue;
    const root = boneRoot(b, plate_map[b.plate]);
    for (const sign of signs) {
      const start = projectSide(root, sign);
      if (!inView(start) || (sign < 0 && root[0] === 0)) continue;
      const dx = b.cy * scale_y * sign, dy = -b.cz * scale_z;
      const norm = Math.hypot(dx,dy);
      const depth = view === "all" ? 5 : 13;
      const tip = [start[0] + dx / norm * depth, start[1] + dy / norm * depth];
      const flange = [-dy / norm * 4, dx / norm * 4];
      const corners = b.group.endsWith("-T") ? [tip.map((v,i) => v - flange[i]),tip] : [tip];
      const color = b.id === selected ? ink.selected : ink.bone;
      const weight = b.id === selected ? 2.6 : 1.65;
      line([start,tip], color, weight);
      line([...corners,tip.map((v,i) => v + flange[i])], color, weight);
      hits.push({ id: b.id, points: [start,tip] });
      const anchor = ["bottom","side"].includes(view) || /^WL[56]$|^SL/.test(b.id) ? start : tip;
      if (sign === 1) notes.push({ id: b.id, anchor, color: ink.bone });
    }
  }
  ctx.restore();

  ctx.font = '11px "Microsoft YaHei", sans-serif';
  ctx.fillStyle = "#536a70";
  ctx.textAlign = "right";
  for (const z of spec.z) {
    const [x,y] = project([y_min,z]);
    ctx.fillText(String(z),x - 6,y + 3);
  }
  ctx.textAlign = "center";
  for (const y of spec.y) {
    const [x] = project([y,z_min]);
    ctx.fillText(String(y),x,bottom + 14);
  }
  ctx.textAlign = "left";
  ctx.fillText("z / m",Math.max(4,left - 27),Math.max(11,top - 5));
  ctx.textAlign = "right";
  ctx.fillText(view === "side" ? "y / m（横向放大）" : view === "bottom" ? "y / m（竖向放大）" : "y / m",
    width - 5,Math.min(height - 3,bottom + 27));

  const label_boxes = [];
  function drawLabel(text, anchor, offset, color, id) {
    ctx.font = '600 11px "Microsoft YaHei", sans-serif';
    const label_width = ctx.measureText(text).width + 7;
    const x = Math.max(label_width/2, Math.min(width - label_width/2, anchor[0] + offset[0]));
    const options = [0,-17,17,-34,34].map((adjust) => {
      const y = Math.max(9, Math.min(height - 9, anchor[1] + offset[1] + adjust));
      return [x - label_width/2,y - 8,x + label_width/2,y + 8];
    });
    const box = options.find(([x0,y0,x1,y1]) => label_boxes.every(
      ([a,b,c,d]) => x1 <= a || c <= x0 || y1 <= b || d <= y0,
    )) ?? options[0];
    label_boxes.push(box);
    const y = (box[1] + box[3]) / 2;
    const leader = [Math.max(box[0],Math.min(box[2],anchor[0])), Math.max(box[1],Math.min(box[3],anchor[1]))];
    line([anchor,leader],color === ink.selected ? color : ink.callout);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(...anchor,1.7,0,2*Math.PI);
    ctx.fill();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text,x,y);
    if (id) hits.push({ id, box });
  }
  if (view === "all" && !Object.keys(state.layout.plates).length) {
    for (const [title,point,offset] of [["顶边舱", [12.3,12.8],[-39,14]],["双舷侧",[13.75,7.3],[-44,0]],
      ["双层底",[-6.8,.92],[0,-35]],["中线",[0,15.8],[-20,-2]]]) {
      drawLabel(title, project(point), offset, ink.plate);
    }
  }
  for (const { id,anchor,color } of notes.filter((entry) => entry.id !== selected)) {
    const offset = labelOffset(view,id);
    if (offset) drawLabel(id,anchor,offset,color,id);
  }
  const focus = notes.find((entry) => entry.id === selected);
  if (focus) drawLabel(focus.id,focus.anchor,labelOffset(view,focus.id) ?? [28,-16],ink.selected,focus.id);
  drawing_hits.set(canvas,{ hits,left,top,right,bottom });
}

function drawingMemberAt(canvas, event) {
  const drawing = drawing_hits.get(canvas);
  if (!drawing) return "";
  const rect = canvas.getBoundingClientRect();
  const x = event.clientX - rect.left, y = event.clientY - rect.top;
  const labels = drawing.hits.filter((hit) => hit.box).reverse();
  const label = labels.find(({ box }) => x >= box[0] && x <= box[2] && y >= box[1] && y <= box[3]);
  if (label) return label.id;
  if (x < drawing.left || x > drawing.right || y < drawing.top || y > drawing.bottom) return "";
  let nearest = 5, id = "";
  for (const hit of drawing.hits) {
    if (!hit.points) continue;
    for (let i = 1; i < hit.points.length; i++) {
      const [a,b] = hit.points[i-1], [c,d] = hit.points[i];
      const dx = c-a, dy = d-b;
      const t = Math.max(0,Math.min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy)));
      const distance = Math.hypot(x-a-t*dx,y-b-t*dy);
      if (distance <= nearest) { nearest = distance; id = hit.id; }
    }
  }
  return id;
}
