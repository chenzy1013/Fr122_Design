"""Saint-Venant 剖面剪切翘曲的 Q1 有限元与 Q5 谱元离散。"""

from statistics import median
from time import perf_counter

import numpy as np
from numpy.polynomial.legendre import Legendre, legder, leggauss, legvander
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve


ORDER = 5
E = 206e9
NU = 0.30
CORNERS = np.array([[0, 0], [ORDER, 0], [ORDER, ORDER], [0, ORDER]])
P = Legendre.basis(ORDER)
# P 的导数根都在实数区间 (-1, 1)。
GLL = np.r_[-1, P.deriv().roots().real, 1]
GLL_WEIGHTS = 2 / (ORDER * (ORDER + 1) * P(GLL)**2)
GLL_NODAL = np.linalg.inv(legvander(GLL, ORDER))
LEG_DERIVATIVE = legder(np.eye(ORDER + 1), axis=0)
BATCH = 128


def bilinear_geometry(q):
    corner_natural = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]])
    xi = (1 + q[:, 0, None] * corner_natural[:, 0]) / 2
    eta = (1 + q[:, 1, None] * corner_natural[:, 1]) / 2
    quad_shape = xi * eta
    quad_diff = np.stack((eta * corner_natural[:, 0] / 2, xi * corner_natural[:, 1] / 2), axis=-1)
    return quad_shape, quad_diff


def shape_functions(q, coefficients=GLL_NODAL):
    quad_shape, quad_diff = bilinear_geometry(q)

    def lagrange(points):
        value = legvander(points, ORDER) @ coefficients
        derivative = legvander(points, ORDER-1) @ LEG_DERIVATIVE @ coefficients
        return value, derivative

    lx, dx = lagrange(q[:, 0])
    ly, dy = lagrange(q[:, 1])
    tensor = lambda a, b: (a[:, :, None] * b[:, None, :]).reshape(len(q), -1)
    return quad_shape, quad_diff, tensor(ly, lx), tensor(ly, dx), tensor(dy, lx)


def tensor_rule(nodes, weights):
    points = np.stack(np.meshgrid(nodes, nodes), axis=-1).reshape(-1, 2)
    return points, np.outer(weights, weights).ravel()


def coordinates(vertices, quad_shape, quad_diff):
    xy = np.einsum("qi,eic->eqc", quad_shape, vertices)
    jac = np.einsum("eic,qij->eqcj", vertices, quad_diff)
    det = jac[..., 0, 0] * jac[..., 1, 1] - jac[..., 0, 1] * jac[..., 1, 0]
    if np.min(det) <= 0:
        raise ValueError("The quadrilateral mesh contains a non-positive Jacobian.")
    return xy, jac, det


def physical_derivatives(jac, det, dx, dy):
    d_y = (dx * jac[..., 1, 1, None] - dy * jac[..., 1, 0, None]) / det[..., None]
    d_z = (dy * jac[..., 0, 0, None] - dx * jac[..., 0, 1, None]) / det[..., None]
    return d_y, d_z


def elevate_mesh(points, quads):
    """Share edge degrees of freedom of the tensor-product elements."""
    edges = {}
    connectivity = np.empty((len(quads), ORDER + 1, ORDER + 1), dtype=np.int32)
    num_nodes = len(points)
    for element, corners in zip(connectivity, quads):
        for (i, j), vertex in zip(CORNERS, corners):
            element[j, i] = vertex
        for k in range(4):
            a, b = corners[k], corners[(k + 1) % 4]
            edge = tuple(sorted((a, b)))
            if edge not in edges:
                edges[edge] = np.arange(num_nodes, num_nodes + ORDER - 1, dtype=np.int32)
                num_nodes += ORDER - 1
            values = edges[edge] if a < b else edges[edge][::-1]
            first, last = CORNERS[k], CORNERS[(k + 1) % 4]
            inner = first + (last-first) // ORDER * np.arange(1, ORDER)[:, None]
            element[inner[:, 1], inner[:, 0]] = values
        count = (ORDER - 1)**2
        element[1:-1, 1:-1] = np.arange(num_nodes, num_nodes + count).reshape(ORDER - 1, ORDER - 1)
        num_nodes += count
    return connectivity.reshape(len(quads), -1), num_nodes


def section_properties(xy, weights):
    z = xy[..., 1]
    area = weights.sum()
    zn = np.sum(weights * z) / area
    return 2 * area, zn, 2 * np.sum(weights * (z - zn)**2)


def poisson_terms(xy, zn, nu):
    y, zeta = xy[..., 0], xy[..., 1] - zn
    return zeta, -nu * y * zeta, nu / 2 * (y**2 - zeta**2)


def assemble(vertices, conn, node_count, zn, nu, integration, basis=shape_functions):
    q, weights = integration
    shape, diff, phi, dx, dy = basis(q)
    size = phi.shape[-1]
    batch = 4096 if size == 4 else BATCH
    stiffness = np.empty((len(conn), size, size))
    local_force = np.empty_like(conn, dtype=float)
    local_measure = np.empty_like(conn, dtype=float)
    for start in range(0, len(conn), batch):
        stop = start + batch
        xy, jac, det = coordinates(vertices[start:stop], shape, diff)
        d_y, d_z = physical_derivatives(jac, det, dx, dy)
        zeta, g_y, g_z = poisson_terms(xy, zn, nu)
        measure = weights * det
        w = measure[..., None]
        stiffness[start:stop] = (d_y.transpose(0, 2, 1) @ (w*d_y)
                                  + d_z.transpose(0, 2, 1) @ (w*d_z))
        local_force[start:stop] = ((measure * (2*(1+nu)*zeta)) @ phi
                                   - np.einsum("eq,eqi->ei", measure*g_y, d_y)
                                   - np.einsum("eq,eqi->ei", measure*g_z, d_z))
        local_measure[start:stop] = measure @ phi
    row = np.repeat(conn, size, axis=1).ravel()
    col = np.tile(conn, (1, size)).ravel()
    system = coo_matrix((stiffness.ravel(), (row, col)), shape=(node_count, node_count)).tocsc()
    target = np.bincount(conn.ravel(), local_force.ravel(), minlength=node_count)
    measure = np.bincount(conn.ravel(), local_measure.ravel(), minlength=node_count)
    return system, target, measure


def solve_elements(vertices, conn, node_count, force, nu, repetitions,
                   integration, sampling, basis, preprocess_start):
    nodes, weights = sampling
    shape, diff, _, dx, dy = basis(nodes)
    xy, jac, det = coordinates(vertices, shape, diff)
    da = det * weights
    area, zn, inertia = section_properties(xy, da)
    frobenius_sq = np.sum(jac**2, axis=(2, 3))
    singular_warning = np.sqrt(np.maximum(frobenius_sq**2 - 4*det**2, 0))
    max_jacobian_condition = float(np.max((frobenius_sq+singular_warning)/(2*det)))
    preprocess = perf_counter() - preprocess_start
    timings = []
    for repeat in range(repetitions):
        clock = perf_counter()
        matrix, target, nodal_area = assemble(vertices, conn, node_count, zn, nu, integration, basis)
        assembled = perf_counter()
        # Fix one arbitrary node for the solve, then enforce zero area mean.
        solution = np.r_[0, spsolve(matrix[1:, 1:], target[1:], use_umfpack=False)]
        solved = perf_counter()
        timings.append({"assembly_s": assembled-clock, "solve_s": solved-assembled,
                        "assembly_and_solve_s": solved-clock})
        if repeat + 1 < repetitions:
            del matrix, target, nodal_area
    clock = perf_counter()
    residual = np.linalg.norm(matrix @ solution-target) / np.linalg.norm(target)
    matrix_nnz = matrix.nnz
    solution -= np.dot(nodal_area, solution) / nodal_area.sum()
    scale = force / (E*inertia)
    shear_factor = E / (2*(1+nu)) * scale
    del matrix, target, nodal_area
    _, g_y, g_z = poisson_terms(xy, zn, nu)
    batch = 4096 if conn.shape[1] == 4 else BATCH
    ty, tz = np.empty_like(da), np.empty_like(da)
    for start in range(0, len(conn), batch):
        sl = slice(start, start+batch)
        d_y, d_z = physical_derivatives(jac[sl], det[sl], dx, dy)
        local = solution[conn[sl]]
        ty[sl] = shear_factor * (np.einsum("eqi,ei->eq", d_y, local) + g_y[sl])
        tz[sl] = shear_factor * (np.einsum("eqi,ei->eq", d_z, local) + g_z[sl])
    result = {
        "quad_count_half": len(conn), "nodes_half": node_count, "free_dof_half": node_count-1,
        "area_m2": area, "z_na_m": zn, "I_m4": inertia,
        "V_recovered_N": float(2*np.sum(tz*da)), "relative_residual": float(residual),
        "matrix_stored_entries": matrix_nnz,
        "max_jacobian_condition": max_jacobian_condition,
        "max_abs_warp_mm": float(1000*abs(scale)*np.abs(solution).max()),
        "preprocess_s": preprocess, "timing_runs": timings,
        "timing_median": {k: median(row[k] for row in timings) for k in timings[0]},
        "postprocess_s": perf_counter()-clock,
    }
    return result, {"quad_corners_yz_m": vertices, "element_connectivity": conn,
                    "sample_coord_yz_m": xy, "omega_m": solution*scale,
                    "omega_scaled": solution, "tau_xy_MPa": ty/1e6, "tau_xz_MPa": tz/1e6}


def run_mesh(points, quads, force, nu, repetitions=1, gauss_points=None):
    start = perf_counter()
    conn, node_count = elevate_mesh(points, quads)
    sampling = tensor_rule(GLL, GLL_WEIGHTS)
    integration = sampling if gauss_points is None else tensor_rule(*leggauss(gauss_points))
    result, fields = solve_elements(points[quads], conn, node_count, force, nu, repetitions,
                                    integration, sampling, shape_functions, start)
    result["max_jacobian_condition_at_gll"] = result.pop("max_jacobian_condition")
    fields["gll_connectivity"] = fields.pop("element_connectivity")
    fields["gll_coord_yz_m"] = fields.pop("sample_coord_yz_m")
    return result, fields


def inverse_map(vertices, physical):
    natural = np.zeros((len(physical), 2))
    for _ in range(15):
        shape, diff = bilinear_geometry(natural)
        jac = np.einsum("ic,qij->qcj", vertices, diff)
        error = physical - shape @ vertices
        if np.max(np.abs(error)) < 5e-14:
            return natural
        delta = np.linalg.solve(jac, error[..., None])[..., 0]
        natural += delta
        if np.max(np.abs(delta)) < 1e-10:
            return natural
    raise ValueError("Could not locate a point within its quadrilateral.")


UNIFORM = np.linspace(-1, 1, ORDER + 1)
Q1_RULE = tensor_rule(*leggauss(2))


def q1_basis(points):
    values, derivatives = bilinear_geometry(points)
    return values, derivatives, values, derivatives[..., 0], derivatives[..., 1]


def uniform_submesh(parent_points, parent_quads):
    """Subdivide each parent in both reference directions, sharing the edge nodes."""
    conn, node_count = elevate_mesh(parent_points, parent_quads)
    parametric = np.stack(np.meshgrid(UNIFORM, UNIFORM), axis=-1).reshape(-1, 2)
    shape, _ = bilinear_geometry(parametric)
    local = np.einsum("qi,eic->eqc", shape, parent_points[parent_quads])
    node_yz = np.empty((node_count, 2))
    node_yz[conn.ravel()] = local.reshape(-1, 2)
    if np.max(np.abs(node_yz[conn] - local)) > 1e-12:
        raise ValueError("Adjacent elements disagree at a shared uniform node.")
    grid = conn.reshape(-1, ORDER+1, ORDER+1)
    subquads = np.stack((grid[:, :-1, :-1], grid[:, :-1, 1:],
                         grid[:, 1:, 1:], grid[:, 1:, :-1]), axis=-1).reshape(-1, 4)
    return node_yz, subquads


def run_q1(parent_points, parent_quads, shear, nu, repetitions=1):
    start = perf_counter()
    points, quads = uniform_submesh(parent_points, parent_quads)
    report, fields = solve_elements(points[quads], quads, len(points), shear, nu, repetitions,
                                    Q1_RULE, Q1_RULE, q1_basis, start)
    return report, fields, points


def rectangle_error(parent_rows):
    z = np.linspace(-1, 1, parent_rows+1)
    points = np.stack(np.meshgrid([0., 1.], z), axis=-1).reshape(-1, 2)
    left = 2*np.arange(parent_rows, dtype=np.int32)
    quads = np.column_stack((left, left+1, left+3, left+2))
    shear = 100000.
    result, fields, _ = run_q1(points, quads, shear, 0.)
    sample = fields["sample_coord_yz_m"][..., 1]
    exact = 3*shear / (2*result["area_m2"]) * (1-sample**2)
    numerical = fields["tau_xz_MPa"]*1e6
    if abs(result["V_recovered_N"]/shear-1) > 1e-9:
        raise ValueError("The rectangle benchmark does not recover the prescribed shear.")
    return float(np.linalg.norm(numerical-exact)/np.linalg.norm(exact))


def verify_q1():
    loose, tight = rectangle_error(2), rectangle_error(4)
    if not tight < 0.6*loose or tight > 0.06:
        raise ValueError("The Q1 stress did not converge to the analytical rectangle solution.")
    return {"vertical_q1_cells": [10, 20], "relative_stress_L2": [loose, tight]}
