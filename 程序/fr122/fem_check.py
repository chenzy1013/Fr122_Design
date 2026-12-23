"""用最终实选截面做二维总纵弯剪对照。"""

from io import BytesIO
from time import perf_counter

import numpy as np
from numpy.polynomial.legendre import leggauss
from shapely import get_parts, union_all
from shapely.geometry import LineString, Polygon, box

from .archive import DIRECTIONS
from .evaluate import deck_lever
from .section_mesh import HALF, LEVELS, decompose_section, mesh_from_blocks, quad_mesh, refine_quads, validate_mesh
from .section_solver import (NU, ORDER, coordinates, inverse_map, physical_derivatives, poisson_terms,
                             q1_basis, run_mesh, run_q1, shape_functions, tensor_rule)


METHODS = (("Q1", run_q1, q1_basis), ("GLL5", run_mesh, shape_functions))


def strip(a, b, thickness):
    return LineString([a, b]).buffer(thickness / 2, cap_style="flat")


def section_parts(model, thickness, profiles):
    plates, parts = {}, []
    radius = model.radius
    bilge_center = np.array([model.b / 2 - radius, radius])
    for i, plate in enumerate(model.plates):
        if not model.effective[i]:
            continue
        key = plate["id"]
        a = (model.y1[i], model.z1[i])
        b = (model.y2[i], model.z2[i])
        t = thickness[i] / 1000
        if key.startswith("BG"):
            split = 1.1 / radius
            lo, hi = (0, split) if key == "BG-01" else (split, np.pi / 2)
            angles = np.linspace(lo, hi, 33)
            direction = np.column_stack((np.sin(angles), -np.cos(angles)))
            outer = bilge_center + (radius + t / 2) * direction
            inner = bilge_center + (radius - t / 2) * direction
            heel = (bilge_center[0], 0) if key == "BG-01" else (model.b / 2, radius)
            flat = strip(a, heel, t) if key == "BG-01" else strip(heel, b, t)
            pieces = [Polygon(np.vstack((outer, inner[::-1]))), flat]
        elif model.open_count[i]:
            pieces = [strip(a, (a[0], model.hole_lo[i]), t),
                      strip((b[0], model.hole_hi[i]), b, t)]
        else:
            pieces = [strip(a, b, t)]
        plates[key] = union_all(pieces)
        parts.extend(pieces)

    for i in np.flatnonzero(model.bone_effective):
        profile = profiles[i]
        host = model.host[i]
        origin = np.array([model.y1[host], model.z1[host]])
        tangent = np.array([model.y2[host], model.z2[host]]) - origin
        if model.plates[host]["id"] == "BG-01":
            tangent = np.array([1., 0.])
        tangent /= np.linalg.norm(tangent)
        normal = np.array([-tangent[1], tangent[0]])
        if normal @ [model.cy[i], model.cz[i]] < 0:
            normal *= -1
        root = np.array([model.by[i], model.bz[i]])
        root += normal * (thickness[host] / 2000 - 0.00005 - (root-origin) @ normal)

        def rectangle(width, start, end):
            local = np.array([[-width/2, start], [width/2, start],
                              [width/2, end], [-width/2, end]]) / 1000
            return Polygon(root + local[:, :1]*tangent + local[:, 1:]*normal)

        h, tw, bf = profile.height, profile.web, profile.bf
        # 腹板略伸入面板或球头内部，避免异宽共边在微米级坐标取整后分离。
        join_mm = .005
        if profile.tee:
            parts.extend((rectangle(tw, 0, h+join_mm), rectangle(bf, h, h+profile.tf)))
        elif bf == tw:
            parts.append(rectangle(tw, 0, h))
        else:
            # 等效球头保留目录面积和形心，外伸部分与腹板组成矩形带。
            web_area = h*tw
            bulb_area = profile.area-web_area
            bulb_center = (profile.area*profile.cg-web_area*h/2)/bulb_area
            bulb_height = min(bulb_area/(bf-tw), 2*(h-bulb_center))
            start, end = bulb_center-bulb_height/2, bulb_center+bulb_height/2
            parts.extend((rectangle(tw, 0, start+join_mm), rectangle(tw+bulb_area/bulb_height, start, end)))
            if h-end > 1e-6:
                parts.append(rectangle(tw, end-join_mm, h))
    return parts, plates


def mesh_section(parts):
    domain = union_all(parts, grid_size=1e-6).intersection(HALF)
    domain = domain.simplify(0.00003, preserve_topology=True)
    if domain.geom_type != "Polygon" or not domain.is_valid:
        raise ValueError("有效钢材区域未连成一体，请核对板段接头和构件位置。")
    spacing, refinements, label = LEVELS[-1]
    try:
        points, quads, _ = mesh_from_blocks(decompose_section(parts, domain), spacing, refinements)
    except ValueError:
        # 分块接口遇到不规则节点时，用 08 的非结构网格保留原钢材域。
        points, quads = quad_mesh(domain, spacing)
        for _ in range(refinements):
            points, quads = refine_quads(points, quads)
        validate_mesh(domain, points, quads)
        label = "非结构四边形网格"
    return domain, points, quads, label


def cut_segments(vertices, height):
    """切线与共用边重合时，取高程以上一侧单元的应力。"""
    cells = np.flatnonzero((vertices[..., 1].min(axis=1) <= height)
                           & (vertices[..., 1].max(axis=1) > height))
    segments = []
    for cell in cells:
        a, b = vertices[cell], np.roll(vertices[cell], -1, axis=0)
        crossing = (a[:, 1] <= height) != (b[:, 1] <= height)
        a, b = a[crossing], b[crossing]
        ys = a[:, 0]+(height-a[:, 1])/(b[:, 1]-a[:, 1])*(b[:, 0]-a[:, 0])
        if len(ys) == 2 and np.ptp(ys) > 1e-12:
            segments.append((cell, ys.min(), ys.max()))
    return segments


def integrate_cut(result, fields, height, spans, basis):
    vertices = fields["quad_corners_yz_m"]
    conn = fields["element_connectivity"]
    solution = fields["omega_scaled"]
    q, w = leggauss(8)

    def integrate(cell, lo, hi):
        width = hi-lo
        xy = np.column_stack(((hi+lo)/2+width/2*q, np.full(len(q), height)))
        xi = inverse_map(vertices[cell], xy)
        shape, diff, _, dx, dz = basis(xi)
        _, jac, det = coordinates(vertices[cell:cell+1], shape, diff)
        _, derivative_z = physical_derivatives(jac, det, dx, dz)
        _, _, g_z = poisson_terms(xy, result["z_na_m"], NU)
        shear = derivative_z[0] @ solution[conn[cell]] + g_z
        return width/2*(w @ shear)/(2*(1+NU)*result["I_m4"])

    groups = {key: np.zeros(2) for key in spans}
    shear_all = 0.
    for cell, lo, hi in cut_segments(vertices, height):
        shear_all += integrate(cell, lo, hi)
        for key, ranges in spans.items():
            for a, b in ranges:
                left, right = max(lo, a), min(hi, b)
                if right-left > 1e-12:
                    groups[key] += (right-left, integrate(cell, left, right))
    return 2*shear_all, groups


def sample_shear(result, fields, basis, sample_points):
    """在 Q1 子单元中心的同一组坐标恢复两个剪应力分量。"""
    corners = fields["quad_corners_yz_m"]
    solution = fields["omega_scaled"]
    conn = fields["element_connectivity"]
    shape, diff, _, dx, dz = basis(sample_points)
    locations = np.empty((len(corners), len(sample_points), 2))
    area = np.empty(locations.shape[:-1])
    shear = np.empty_like(locations)
    scale = 1 / (2*(1+NU)*result["I_m4"]*1e6)
    for start in range(0, len(corners), 4096):
        rows = slice(start, start+4096)
        xy, jac, det = coordinates(corners[rows], shape, diff)
        grad_y, grad_z = physical_derivatives(jac, det, dx, dz)
        _, g_y, g_z = poisson_terms(xy, result["z_na_m"], NU)
        omega = solution[conn[rows]]
        locations[rows], area[rows] = xy, 4*det
        shear[rows, :, 0] = scale*(np.einsum("eqi,ei->eq", grad_y, omega)+g_y)
        shear[rows, :, 1] = scale*(np.einsum("eqi,ei->eq", grad_z, omega)+g_z)
    return locations.reshape(-1, 2), area.ravel(), shear.reshape(-1, 2)


def prepare_section(final):
    """同一钢材域和母网格各求一次单位剪力，供多组载荷使用。"""
    start = perf_counter()
    section = final["section"]
    model = section.m
    parts, plates = section_parts(model, section.t, final["profiles"])
    domain, points, quads, mesh_name = mesh_section(parts)
    height = section.zn
    line = LineString([(0, height), (HALF.bounds[2], height)])
    ids = [key for key in final["na_names"] if key != "—"]
    if not ids or any(key not in plates for key in ids):
        raise ValueError("课程中和轴处缺少总纵有效的承剪板，请检查剖面布置。")
    spans = {key: [(part.bounds[0], part.bounds[2])
                   for part in get_parts(plates[key].intersection(line)) if part.length > 0]
             for key in ids}
    ordered = sorted(interval for intervals in spans.values() for interval in intervals)
    if any(a[1] > b[0]+1e-9 for a, b in zip(ordered, ordered[1:])):
        raise ValueError("中和轴切线上的承剪板存在重叠，请核对板段位置。")
    above = domain.intersection(box(0, height, HALF.bounds[2], HALF.bounds[3]))
    methods, samples = {}, {}
    axis = (np.arange(ORDER)+0.5)*2/ORDER-1
    centers, _ = tensor_rule(axis, np.ones(ORDER))
    for name, solver, basis in METHODS:
        result, fields, *_ = solver(points, quads, 1.0, NU)
        if not (abs(result["V_recovered_N"]-1) <= 1e-7 and result["relative_residual"] <= 1e-7):
            raise ValueError(f"{name} 剪力平衡或方程残差检查未通过。")
        if name == "GLL5":
            fields["element_connectivity"] = fields.pop("gll_connectivity")
        shear_all, groups = integrate_cut(result, fields, height, spans, basis)
        if any(b <= 0 for b, _ in groups.values()):
            raise ValueError(f"{name} 未取得指定承剪板的切线交段。")
        methods[name] = (result, shear_all, groups)
        samples[name] = sample_shear(result, fields, basis, np.zeros((1, 2)) if name == "Q1" else centers)
        del fields
    xy, area, q1 = samples["Q1"]
    gll_xy, _, gll = samples["GLL5"]
    if not np.allclose(xy, gll_xy, rtol=0, atol=1e-12):
        raise ValueError("Q1 和 GLL5 未在相同坐标取样。")
    result = methods["Q1"][0]
    if not np.isclose(2*area.sum(), result["area_m2"], rtol=1e-9, atol=0):
        raise ValueError("共同取样面积与剖面面积不一致。")
    relative_l2 = np.sqrt(np.sum(area[:, None]*(q1-gll)**2)/np.sum(area[:, None]*gll**2))
    # 云图每个母单元采用同组子单元采样值的面积加权平均。
    areas = area.reshape(-1, ORDER**2)
    sample_area = areas.sum(axis=1)
    fields = {name: np.einsum("eq,eqi->ei", areas, shear.reshape(-1, ORDER**2, 2))/sample_area[:, None]
              for name, shear in (("Q1", q1), ("GLL5", gll))}
    return dict(section=section, delta=final["delta"], methods=methods, mesh=mesh_name,
                parent_elements_half=len(quads), reference_height_m=height,
                vertices=points[quads], fields=fields, relative_l2=float(relative_l2),
                cut_static=float(2*above.area*(above.centroid.y-result["z_na_m"])),
                compute_s=perf_counter()-start)


def check_loads(prepared, rules):
    section = prepared["section"]
    moment, force = rules.m_total, rules.f_total
    values = (
        ("甲板纵向正应力", moment/(1000*section.wd), rules.sigma_allow),
        ("船底纵向正应力", -moment/(1000*section.wb), rules.sigma_allow),
        ("中和轴合并剪应力", force*section.s/(section.inert*prepared["delta"]), rules.tau_allow),
    )
    compare, panels, properties, sensitivity, checks = [], [], [], [], {}
    deck_z = section.zn+section.inert/section.wd
    for name, (result, shear_all, groups) in prepared["methods"].items():
        width, shear = sum(groups.values(), np.zeros(2))
        z_na, inertia = result["z_na_m"], result["I_m4"]
        stresses = (values[0][1], values[1][1], force*shear/(width*1e3))
        for i, direction in enumerate(DIRECTIONS):
            for (item, ref, limit), numerical in zip(values, stresses):
                value = numerical[i]
                compare.append((direction, name, item, ref[i], value, value-ref[i], limit, abs(value)/limit,
                                "超过限值" if abs(value) > limit else "限值内"))
            for key, (b, q) in groups.items():
                panels.append((direction, name, key, 2000*b, force[i]*q/(b*1e3)))
        properties.extend((name, key, ref, val, val-ref) for key, ref, val in (
            ("总纵有效面积_m²", section.area, result["area_m2"]),
            ("中和轴高程_m", section.zn, z_na),
            ("中和轴惯性矩_m⁴", section.inert, inertia),
            ("分项中和轴以上静矩_m³", section.s, prepared["cut_static"]),
            ("双舷承剪合计宽度_mm", prepared["delta"], 2000*width),
        ))
        rebuilt_arm = deck_lever(section.m, z_na)
        for i, direction in enumerate(DIRECTIONS):
            for item, ref, arm in (("甲板", values[0][1][i], rebuilt_arm), ("船底", values[1][1][i], -z_na)):
                value = moment[i]*arm/(1000*inertia)
                sensitivity.append((direction, name, item, ref, value, value-ref, rules.sigma_allow,
                                    "超过限值" if abs(value) > rules.sigma_allow else "限值内"))
        checks[name] = dict(elements_half=result["quad_count_half"], free_dof_half=result["free_dof_half"],
                            shear_recovery_relative_error=abs(result["V_recovered_N"]-1),
                            linear_relative_residual=result["relative_residual"],
                            assembly_and_solve_s=result["timing_median"]["assembly_and_solve_s"],
                            cut_equilibrium=[dict(direction=direction, full_cut_kN=f*shear_all,
                                                  formula_same_geometry_kN=f*prepared["cut_static"]/inertia,
                                                  bearing_plates_kN=2*f*shear)
                                             for direction, f in zip(DIRECTIONS, force)])
    diagnostics = dict(mesh=prepared["mesh"], parent_elements_half=prepared["parent_elements_half"],
                       reference_height_m=section.zn, deck_check_height_m=deck_z, nu=NU,
                       bending_basis="分项截面模数", methods=checks,
                       shear_field_relative_L2_pct=100*prepared["relative_l2"], compute_s=prepared["compute_s"])
    return compare, panels, properties, sensitivity, diagnostics


def plot_limits(sections, rules):
    """同一工况的两个截面与两种方法共用色标。"""
    shear = np.concatenate([field for section in sections for field in section["fields"].values()])
    shear_limits = np.quantile(abs(shear), .998, axis=0)*max(abs(rules.f_total))*1000
    normal_limit = max(rules.sigma_allow, *(max(abs(rules.m_total))/(1000*min(s["section"].wd, s["section"].wb))
                                           for s in sections))
    return normal_limit, *shear_limits


def stress_image(prepared, rules, method, limits):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.collections import PolyCollection
    from matplotlib.colors import LinearSegmentedColormap, Normalize
    from matplotlib.figure import Figure

    vertices = prepared["vertices"]
    section = prepared["section"]
    heights = vertices.mean(axis=1)[:, 1]
    bending = (heights-section.zn)/(section.inert*1000)
    components = (bending, *prepared["fields"][method].T)
    figure = Figure(figsize=(13, 8), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots(2, 3, sharex=True, sharey=True)
    figure.supxlabel("y/m")
    figure.supylabel("z/m")
    colors = LinearSegmentedColormap.from_list("shear", ["#184a83", "#d2dae1", "#a43529"])
    # 加宽单元的同色轮廓，以便在整剖面图中辨认薄板和骨材的应力分布。
    display_linewidth = 1.6
    for column, (unit, limit, symbol) in enumerate(zip(components, limits, (r"$\sigma_{xx}$", r"$\tau_{xy}$", r"$\tau_{xz}$"))):
        norm = Normalize(-(limit or 1), limit or 1)
        for row, (moment, force) in enumerate(zip(rules.m_total, rules.f_total)):
            axis = axes[row, column]
            value, label = (moment, "kN·m") if column == 0 else (force*1000, "kN")
            heading = moment if column == 0 else force
            plot = PolyCollection(vertices, array=value*unit, cmap=colors, norm=norm,
                                  edgecolors="face", linewidths=display_linewidth)
            axis.add_collection(plot, autolim=True)
            axis.autoscale_view()
            axis.axhline(section.zn, color="#536a70", linewidth=.65, linestyle="--")
            axis.set_aspect("equal")
            axis.set_title(f"{heading:+.0f}{label}  {symbol}")
        figure.colorbar(plot, ax=axes[:, column], label="MPa", extend="both")
    image = BytesIO()
    figure.savefig(image, dpi=150, format="png")
    return image.getvalue()
