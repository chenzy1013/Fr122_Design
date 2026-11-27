function plate_edge(plate, { b, radius }) {
  const start = [plate.y1, plate.z1];
  const end = [plate.y2, plate.z2];
  if (!plate.id.startsWith("BG")) return [start, end];

  // 按舭部半径重建圆弧，沿用报告中 1.1 m 的分段弧长。
  const first = plate.id === "BG-01";
  const from = first ? 0 : 1.1 / radius;
  const to = first ? 1.1 / radius : Math.PI / 2;
  const curve = Array.from({ length: 21 }, (_, index) => {
    const angle = from + (to - from) * index / 20;
    return [b / 2 - radius + radius * Math.sin(angle), radius * (1 - Math.cos(angle))];
  });
  return first ? [start, ...curve] : [...curve, end];
}

function create_section(canvas, select_member) {
  const context = canvas.getContext("2d");
  let current;
  let paths = [];

  function draw() {
    if (!current || !canvas.clientWidth) return;
    const { model, stage, active } = current;
    const { width, height } = canvas.getBoundingClientRect();
    const pixel_ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * pixel_ratio);
    canvas.height = Math.round(height * pixel_ratio);
    context.setTransform(pixel_ratio, 0, 0, pixel_ratio, 0, 0);

    const half_width = model.b / 2;
    const upper = Math.ceil(Math.max(model.depth, ...model.plates.flatMap(p => [p.z1, p.z2])));
    const extent = Math.ceil(half_width);
    const zoom = Math.min((width - 55) / (2 * extent), (height - 47) / upper);
    const baseline = (height + upper * zoom) / 2 - 3;
    const point = ([y, z]) => [width / 2 + y * zoom, baseline - z * zoom];
    paths = [];

    function line(points, color, thickness = 1, dash = []) {
      context.strokeStyle = color;
      context.lineWidth = thickness;
      context.setLineDash(dash);
      context.beginPath();
      context.moveTo(...points[0]);
      for (const coordinate of points.slice(1)) context.lineTo(...coordinate);
      context.stroke();
    }

    function member(id, points, color, thickness, dash) {
      const projected = points.map(point);
      paths.push({ id, points: projected, color, thickness, dash });
      line(projected, color, thickness, dash);
    }

    context.font = '11px "Segoe UI", sans-serif';
    context.fillStyle = "#52697c";
    for (let level = 0; level <= upper; level += 2) {
      line([point([-extent, level]), point([extent, level])], "#dfe9ee");
      context.fillText(String(level), point([-extent, level])[0] - 20, point([-extent, level])[1] + 4);
    }
    context.textAlign = "center";
    for (let y = -12; y <= 12; y += width < 480 ? 4 : 2) {
      line([point([y, 0]), point([y, upper])], y === 0 ? "#9bafbd" : "#e3ecf1", 1, y === 0 ? [4, 4] : []);
      context.fillText(String(y), point([y, 0])[0], baseline + 17);
    }
    const neutral_axis = stage?.section.zn;
    if (neutral_axis !== undefined) {
      line([point([-extent, neutral_axis]), point([extent, neutral_axis])], "#a76328", 1.2, [5, 4]);
    }

    model.plates.forEach((plate, index) => {
      const edge = plate_edge(plate, model);
      const thickness = 1.25 + Math.min((stage?.plate[index].t ?? 15) / 24, 1.7);
      for (const sign of plate.count === 1 ? [1] : [1, -1]) {
        member(plate.id, edge.map(([y, z]) => [y * sign, z]), plate.effective ? "#29485b" : "#8597a6",
          thickness, plate.effective ? [] : [4, 3]);
      }
    });
    model.bones.forEach((bone, index) => {
      const tee = !stage && bone.group.endsWith("-T");
      const depth = stage ? stage.bone[index].depth / 1000 : tee ? .48 : .3;
      const dy = bone.direction === "向内舷" ? -1 : bone.direction === "向外舷" ? 1 : Math.sqrt(Math.max(0, 1 - bone.cz ** 2));
      for (const sign of bone.count === 1 ? [1] : [1, -1]) {
        member(bone.id, [[sign * bone.y, bone.z], [sign * (bone.y + depth * dy), bone.z + depth * bone.cz]], tee ? "#8f4fa0" : "#0e8275", tee ? 3 : 2);
      }
    });
    for (const path of paths) {
      if (path.id === active) line(path.points, "#006954", path.thickness + 3);
    }
    context.setLineDash([]);
  }

  canvas.addEventListener("click", event => {
    const { left, top } = canvas.getBoundingClientRect();
    const x = event.clientX - left;
    const y = event.clientY - top;
    let closest = "";
    let distance = 9;
    for (const { id, points } of paths) {
      for (let index = 1; index < points.length; index++) {
        const [a, b] = points[index - 1];
        const dx = points[index][0] - a;
        const dy = points[index][1] - b;
        const fraction = Math.max(0, Math.min(1, ((x - a) * dx + (y - b) * dy) / (dx * dx + dy * dy)));
        const gap = Math.hypot(x - a - fraction * dx, y - b - fraction * dy);
        if (gap < distance) {
          distance = gap;
          closest = id;
        }
      }
    }
    if (closest) select_member(closest);
  });
  new ResizeObserver(draw).observe(canvas);
  return (model, stage, active) => {
    current = { model, stage, active };
    draw();
  };
}

export { create_section };
