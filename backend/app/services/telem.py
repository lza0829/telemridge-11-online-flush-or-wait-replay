from __future__ import annotations
import sqlite3
from app.services.common import now


def get_policy(conn: sqlite3.Connection) -> sqlite3.Row:
    return conn.execute("SELECT * FROM policy WHERE id=1").fetchone()


ONLINE_PENDING_MODES = ("自动转在缓", "仍等补传")


def pending_row_count(conn: sqlite3.Connection, device_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM buffer_rows WHERE device_id=? AND status='待补'",
        (device_id,),
    ).fetchone()
    return int(row["c"] or 0)


def status_counts(conn: sqlite3.Connection, device_id: int) -> dict:
    counts = {"在缓": 0, "待补": 0, "已发": 0}
    for r in conn.execute(
        "SELECT status, COUNT(*) AS c FROM buffer_rows WHERE device_id=? GROUP BY status",
        (device_id,),
    ).fetchall():
        counts[r["status"]] = int(r["c"])
    return counts


def apply_online_pending(conn: sqlite3.Connection, device_id: int, mode: str) -> dict:
    """标上线后处置该端的待补行。

    自动转在缓：待补行转成可被普通回执消化的“在缓”，积压清零。
    仍等补传：待补行与积压原样保留，直到补传窗推送。
    两种听法互斥，积压计数始终与该端实际待补行数对齐。
    """
    if mode == "自动转在缓":
        cur = conn.execute(
            "UPDATE buffer_rows SET status='在缓' WHERE device_id=? AND status='待补'",
            (device_id,),
        )
        converted = cur.rowcount
        pending_after = 0
    elif mode == "仍等补传":
        converted = 0
        pending_after = pending_row_count(conn, device_id)
    else:
        raise ValueError(f"未知上线待补听法: {mode}")
    # 积压计数只对齐本端，不牵动他端
    conn.execute(
        "UPDATE disconnects SET pending=? WHERE device_id=?",
        (pending_after, device_id),
    )
    return {"mode": mode, "converted": converted, "pending_after": pending_after}


def active_depth(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM buffer_rows WHERE status IN ('在缓','待补')"
    ).fetchone()
    return int(row["c"] or 0)


def next_seq(conn: sqlite3.Connection, device_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0) AS m FROM buffer_rows WHERE device_id=?",
        (device_id,),
    ).fetchone()
    return int(row["m"] or 0) + 1


def add_event(conn: sqlite3.Connection, device_id: int | None, kind: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
        (device_id, kind, detail, now()),
    )


def refresh_verify(conn: sqlite3.Connection) -> None:
    pol = get_policy(conn)
    depth = active_depth(conn)
    online = conn.execute("SELECT COUNT(*) AS c FROM devices WHERE online='是'").fetchone()["c"]
    pending = conn.execute("SELECT COALESCE(SUM(pending),0) AS c FROM disconnects").fetchone()["c"]
    acked = conn.execute("SELECT COUNT(*) AS c FROM acks").fetchone()["c"]
    proj = (
        f"深度={depth}/{pol['buffer_cap']};软={pol['soft_water']};硬={pol['hard_water']};"
        f"背压={pol['backpressure']};稀样每{pol['downsample_n']}条;"
        f"在线端={online};断线积压={pending};回执数={acked}"
    )
    conn.execute("DELETE FROM verify_proj")
    conn.execute(
        "INSERT INTO verify_proj(kind, projection, at) VALUES (?,?,?)",
        ("综合", proj, now()),
    )


def should_downsample(conn: sqlite3.Connection, device_id: int, seq: int) -> bool:
    pol = get_policy(conn)
    n = max(1, int(pol["downsample_n"]))
    if pol["backpressure"] != "降采样":
        return False
    return seq % n != 1


def admit_sample(conn: sqlite3.Connection, device_id: int, payload: str) -> dict:
    pol = get_policy(conn)
    if pol["frozen"] == "是":
        return {"ok": False, "reason": "策略冻结", "status": "拒收"}
    depth = active_depth(conn)
    seq = next_seq(conn, device_id)
    disc = conn.execute(
        "SELECT since FROM disconnects WHERE device_id=?", (device_id,)
    ).fetchone()
    offline = disc and disc["since"]

    if depth >= int(pol["hard_water"]):
        mode = pol["backpressure"]
        if mode == "丢弃":
            add_event(conn, device_id, "背压丢弃", f"seq={seq}|depth={depth}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位丢弃", "status": "丢弃", "seq": seq}
        if mode == "降采样" and should_downsample(conn, device_id, seq):
            add_event(conn, device_id, "稀样跳过", f"seq={seq}")
            refresh_verify(conn)
            return {"ok": False, "reason": "稀样跳过", "status": "稀样", "seq": seq}
        if mode == "拒收":
            add_event(conn, device_id, "背压拒收", f"seq={seq}|depth={depth}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位拒收", "status": "拒收", "seq": seq}

    status = "待补" if offline else "在缓"
    conn.execute(
        "INSERT INTO buffer_rows(device_id, seq, payload, status, at) VALUES (?,?,?,?,?)",
        (device_id, seq, payload, status, now()),
    )
    if offline:
        conn.execute(
            "UPDATE disconnects SET pending=pending+1 WHERE device_id=?",
            (device_id,),
        )
    add_event(conn, device_id, "入缓", f"seq={seq}|{status}")
    refresh_verify(conn)
    return {"ok": True, "reason": "已入缓", "status": status, "seq": seq, "depth": active_depth(conn)}
