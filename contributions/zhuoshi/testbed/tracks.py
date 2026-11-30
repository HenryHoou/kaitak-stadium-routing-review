"""Display-only frames in stable spectator order. Little-endian x, y, state, gate per row."""
import base64
import struct


def frame(tb):
    row = struct.Struct("<ffBB")
    gates = tb.v.gates
    gate_indices = {g: i for i, g in enumerate(gates)}
    positions = {tb.active[a]: xy for a, xy in tb.previous.items()}
    data = bytearray(row.size * tb.n)
    for i, (_, seat) in enumerate(tb.seats):
        xy = positions.get(i)
        if tb.zones[i] < 0:
            status = 4
        elif xy is None:
            status = 0
        else:
            status = tb.route_reason.get(i, 1)
        x, y = seat if xy is None else xy
        row.pack_into(data, i * row.size, x, y, status, gate_indices[tb.targets[i]])
    return {"t": tb.t, "gates": gates, "rows": base64.b64encode(data).decode("ascii")}

