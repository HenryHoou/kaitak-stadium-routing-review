"""Congestion-aware dynamic routing on the registered directed walking graph.

Periodically recomputes shortest-path cost fields and forward successors on the
exact same registered directed network using exponentially smoothed spatial
crowd densities. Physical movement duration still uses the registered static
edge travel times; the dynamic field governs route choice only.
"""
from __future__ import annotations

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

FINE_BIN_M = 1.2
MACRO_BIN_M = 4.8
HEIGHT_BAND_M = 1.5
REPLAN_INTERVAL_S = 15.0


def _spatial_bins(xy: np.ndarray, z: np.ndarray, size_m: float):
    ix = np.floor(xy[:, 0].astype(np.float64) / size_m).astype(np.int64)
    iy = np.floor(xy[:, 1].astype(np.float64) / size_m).astype(np.int64)
    iz = np.rint(z.astype(np.float64) / HEIGHT_BAND_M).astype(np.int64)
    x0, y0, z0 = int(ix.min()) - 1, int(iy.min()) - 1, int(iz.min()) - 1
    nx = int(ix.max() - x0) + 3
    ny = int(iy.max() - y0) + 3
    nz = int(iz.max() - z0) + 3
    keys = ((ix - x0) * ny + (iy - y0)) * nz + (iz - z0)
    uniq, inv = np.unique(keys, return_inverse=True)
    return dict(
        size_m=float(size_m),
        area_m2=float(size_m * size_m),
        x0=x0, y0=y0, z0=z0, nx=nx, ny=ny, nz=nz,
        uniq=uniq,
        node_bin=inv.astype(np.int32),
        count=len(uniq),
    )


def _count_active_in_bins(spec: dict, x: np.ndarray, y: np.ndarray, h: np.ndarray) -> np.ndarray:
    counts = np.zeros(spec["count"], dtype=np.float64)
    if not len(x):
        return counts
    ix = np.floor(x.astype(np.float64) / spec["size_m"]).astype(np.int64) - spec["x0"]
    iy = np.floor(y.astype(np.float64) / spec["size_m"]).astype(np.int64) - spec["y0"]
    iz = np.rint(h.astype(np.float64) / HEIGHT_BAND_M).astype(np.int64) - spec["z0"]
    valid = ((ix >= 0) & (ix < spec["nx"])
             & (iy >= 0) & (iy < spec["ny"])
             & (iz >= 0) & (iz < spec["nz"]))
    if not np.any(valid):
        return counts
    keys = (ix[valid] * spec["ny"] + iy[valid]) * spec["nz"] + iz[valid]
    pos = np.searchsorted(spec["uniq"], keys)
    matched = (pos < spec["count"]) & (spec["uniq"][np.minimum(pos, spec["count"] - 1)] == keys)
    if np.any(matched):
        np.add.at(counts, pos[matched], 1.0)
    return counts


class DynamicRouter:
    """Re-solves congestion-weighted cost fields on the registered base and pitch graphs."""

    def __init__(
        self,
        base_n: int,
        xy: np.ndarray,
        z: np.ndarray,
        areas: np.ndarray,
        ptr: np.ndarray,
        idx: np.ndarray,
        cost: np.ndarray,
        portal: np.ndarray,
        static_field: np.ndarray,
        pitch: dict | None = None,
        pitch_start: int = -1,
        *,
        interval_s: float = REPLAN_INTERVAL_S,
        ema_alpha: float = 0.30,
        flat_k: float = 3.5,
        bottleneck_k: float = 6.0,
        entry_penalty_s: float = 4.0,
        max_mult: float = 60.0,
    ):
        self.base_n = int(base_n)
        self.interval_s = float(interval_s)
        self.ema_alpha = float(ema_alpha)
        self.flat_k = float(flat_k)
        self.bottleneck_k = float(bottleneck_k)
        self.entry_penalty_s = float(entry_penalty_s)
        self.max_mult = float(max_mult)
        self.pitch_start = int(pitch_start)
        self.replan_count = 0

        # Build the exact registered transpose CSR (rows = dst, cols = src) once.
        base_ptr = ptr[: base_n + 1]
        nnz = int(base_ptr[-1])
        src = np.repeat(np.arange(base_n, dtype=np.int32), np.diff(base_ptr))
        dst = idx[:nnz].astype(np.int32, copy=False)
        base_cost = cost[:nnz].astype(np.float64, copy=False)
        base_portal = portal[:nnz].astype(bool, copy=False)
        # Coalesce duplicate (dst, src) keeping minimum registered duration.
        order = np.lexsort((base_portal, base_cost, src, dst))
        dst_s, src_s, cost_s, portal_s = dst[order], src[order], base_cost[order], base_portal[order]
        keep = np.r_[True, (dst_s[1:] != dst_s[:-1]) | (src_s[1:] != src_s[:-1])]
        dst_s, src_s, cost_s, portal_s = dst_s[keep], src_s[keep], cost_s[keep], portal_s[keep]

        indptr = np.r_[0, np.bincount(dst_s, minlength=base_n).cumsum()].astype(np.int64)
        self.gt = csr_matrix((cost_s.copy(), src_s.astype(np.int32, copy=False), indptr), shape=(base_n, base_n))
        self.base_cost = self.gt.data.copy()
        self.dst_node = dst_s.astype(np.int32, copy=False)
        src_node = src_s
        self.is_bottleneck = (
            portal_s
            | (areas[src_node] != areas[self.dst_node])
            | (np.abs(z[src_node] - z[self.dst_node]) > 0.15)
        )

        self.fine_spec = _spatial_bins(xy[:base_n], z[:base_n], FINE_BIN_M)
        self.macro_spec = _spatial_bins(xy[:base_n], z[:base_n], MACRO_BIN_M)
        self.ema_fine = np.zeros(self.fine_spec["count"], dtype=np.float64)
        self.ema_macro = np.zeros(self.macro_spec["count"], dtype=np.float64)

        self.sinks = [np.flatnonzero(static_field[e, :base_n] == 0).astype(np.int32)
                      for e in range(static_field.shape[0])]

        # Optional concert-floor fine mesh state for dynamic North/South gate balancing.
        self.pitch = None
        if pitch is not None and pitch_start >= 0 and "edges" in pitch:
            p_src, p_dst, p_cost, p_entry, p_landings, p_back, p_crossing = pitch["edges"]
            p_size = len(pitch["points"])
            p_fine = _spatial_bins(
                pitch["points"],
                np.full(p_size, pitch["level"], dtype=np.float32),
                FINE_BIN_M,
            )
            self.pitch = dict(
                size=p_size,
                src=p_src,
                dst=p_dst,
                cost=p_cost.astype(np.float64, copy=False),
                entry=p_entry,
                landings=p_landings,
                back=p_back,
                crossing=p_crossing.astype(np.float64, copy=False),
                fine_spec=p_fine,
                ema_fine=np.zeros(p_fine["count"], dtype=np.float64),
            )

    def update(
        self,
        active_x: np.ndarray,
        active_y: np.ndarray,
        active_z: np.ndarray,
        active_ep: np.ndarray,
        field: np.ndarray,
        parent: np.ndarray,
    ) -> int:
        """Update dynamic fields and successors in-place for destinations with active walkers."""
        cur_fine = _count_active_in_bins(self.fine_spec, active_x, active_y, active_z)
        cur_macro = _count_active_in_bins(self.macro_spec, active_x, active_y, active_z)
        a = self.ema_alpha
        self.ema_fine = (1.0 - a) * self.ema_fine + a * cur_fine
        self.ema_macro = (1.0 - a) * self.ema_macro + a * cur_macro

        rho_fine_node = self.ema_fine[self.fine_spec["node_bin"]] / self.fine_spec["area_m2"]
        rho_macro_node = self.ema_macro[self.macro_spec["node_bin"]] / self.macro_spec["area_m2"]
        rho_eff = 0.5 * rho_fine_node + 0.5 * rho_macro_node

        node_flat_mult = np.minimum(1.0 + self.flat_k * (rho_eff ** 2), self.max_mult)
        node_bneck_mult = np.minimum(1.0 + self.bottleneck_k * (rho_eff ** 2), self.max_mult * 1.5)
        node_entry_pen = self.entry_penalty_s * rho_fine_node

        d = self.dst_node
        mult = np.where(self.is_bottleneck, node_bneck_mult[d], node_flat_mult[d])
        pen = np.where(self.is_bottleneck, node_entry_pen[d], 0.0)
        self.gt.data[:] = self.base_cost * mult + pen

        if self.pitch is not None:
            p = self.pitch
            p_cur = _count_active_in_bins(p["fine_spec"], active_x, active_y, active_z)
            p["ema_fine"] = (1.0 - a) * p["ema_fine"] + a * p_cur
            p_rho = p["ema_fine"][p["fine_spec"]["node_bin"]] / p["fine_spec"]["area_m2"]
            p_mult = np.minimum(1.0 + self.flat_k * (p_rho ** 2), self.max_mult)
            p_edge_cost = p["cost"] * p_mult[p["dst"]]
            land_pen = node_entry_pen[p["landings"]]
            p_cross_cost = p["crossing"] * node_bneck_mult[p["landings"][p["back"]]] + land_pen[p["back"]]

        active_eps = np.unique(active_ep)
        updated = 0
        for e in active_eps:
            e = int(e)
            sinks = self.sinks[e]
            if not len(sinks):
                continue
            dist, pred, _ = dijkstra(
                self.gt, directed=True, indices=sinks, min_only=True, return_predecessors=True
            )
            dist[sinks] = 0.0
            field[e, : self.base_n] = dist.astype(np.float32)
            parent[e, : self.base_n] = pred.astype(np.int32)
            updated += 1

            if self.pitch is not None:
                p = self.pitch
                size = p["size"]
                landings = p["landings"]
                receiver = dist[landings]
                ok = np.isfinite(receiver)
                if not np.any(ok):
                    continue
                sink_id = size + len(landings)
                rows = np.r_[p["dst"], size + p["back"], np.full(int(ok.sum()), sink_id, dtype=np.int32)]
                cols = np.r_[p["src"], p["entry"], size + np.flatnonzero(ok).astype(np.int32)]
                vals = np.r_[p_edge_cost, p_cross_cost, receiver[ok]]
                rev = csr_matrix((vals, (rows, cols)), shape=(sink_id + 1, sink_id + 1))
                p_dist, p_pred = dijkstra(rev, directed=True, indices=sink_id, return_predecessors=True)
                nxt = p_pred[:size].astype(np.int32)
                outside = nxt >= size
                inside = (nxt >= 0) & ~outside
                nxt[outside] = landings[nxt[outside] - size]
                nxt[inside] += self.pitch_start
                field[e, self.pitch_start : self.pitch_start + size] = p_dist[:size].astype(np.float32)
                parent[e, self.pitch_start : self.pitch_start + size] = nxt

        self.replan_count += 1
        return updated
