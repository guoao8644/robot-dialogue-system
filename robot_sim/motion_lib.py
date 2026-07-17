"""Load Kimodo-generated motion clips (data/motions/<name>/sample_1.npz).

Each npz stores, at 50 fps:
    jp  float32[T, 29]  joint angles in IsaacLab order
    bq  float32[T, 4]   torso quaternion (wxyz), relative to upright

The clips were generated for the SONIC whole-body controller, which expects
IsaacLab joint order.  For kinematic playback in MuJoCo we permute them back
to MuJoCo XML order (left leg, right leg, waist, left arm, right arm).
"""
from pathlib import Path

import numpy as np

MOTION_FPS = 50.0

# MUJOCO_TO_ISAACLAB[mj] gives, for each MuJoCo joint index, its position in
# the IsaacLab ordering (same table as the reference generate_motions.py).
MUJOCO_TO_ISAACLAB = np.array([
     0,  6, 12,  1,  7, 13,  2,  8, 14,
     3,  9, 15, 22,  4, 10, 16, 23,
     5, 11, 17, 24, 18, 25, 19, 26,
    20, 27, 21, 28,
], dtype=np.int64)

# jp_isaac = jp_mujoco[MUJOCO_TO_ISAACLAB]  =>  jp_mujoco = jp_isaac[ISAAC_INV]
ISAAC_INV = np.argsort(MUJOCO_TO_ISAACLAB)

# 自然な直立ポーズ（腕を下ろした状態）。コントローラのアイドルポーズも
# ここから作られる。
# 注意: G1 の肘関節はゼロ位置で前腕が「水平前方」を向く設計のため、
# 全ゼロだと両腕を前に上げた姿勢になってしまう。前腕が自然に垂れ下がるのは
# 肘 ≈ 1.28 rad（g1.xml の "stand" キーフレームと同じ値。FK 実測で鉛直から 14°）。
IDLE_POSE = np.zeros(29, dtype=np.float32)
IDLE_POSE[15], IDLE_POSE[16], IDLE_POSE[18] = 0.2, 0.2, 1.28   # 左: 肩P, 肩R, 肘
IDLE_POSE[22], IDLE_POSE[23], IDLE_POSE[25] = 0.2, -0.2, 1.28  # 右: 肩P, 肩R, 肘

# 体幹の傾き (bq) は、できる限り腰関節 (waist_pitch / waist_roll) に振り替える。
# 実機の G1 は浮遊基底を傾けられない（＝全身を板のように倒すと転倒する）ため、
# お辞儀などは腰関節の可動域 (±0.52 rad ≈ 30°) の範囲で「腰を曲げて」表現する
# のが自然。腰で吸収しきれない超過分だけを基底の傾きとして残し、さらに
# RESIDUAL_LEAN_SCALE 倍に抑える（WBC のバランス由来の誇張を除去）。
WAIST_PITCH_LIMIT = 0.50   # rad（関節可動域 ±0.52 に安全マージン）
WAIST_ROLL_LIMIT = 0.50
RESIDUAL_LEAN_SCALE = 0.35
WR_IDX, WP_IDX = 13, 14    # waist_roll / waist_pitch (MuJoCo順)


def _transfer_lean_to_waist(jq, bq):
    """bq の前後傾・左右傾を腰関節へ移し、残差のみ基底クォータニオンに返す。"""
    pitch = 2.0 * np.arcsin(np.clip(bq[:, 2], -1.0, 1.0))
    roll = 2.0 * np.arcsin(np.clip(bq[:, 1], -1.0, 1.0))
    total_p = jq[:, WP_IDX] + pitch
    total_r = jq[:, WR_IDX] + roll
    jq[:, WP_IDX] = np.clip(total_p, -WAIST_PITCH_LIMIT, WAIST_PITCH_LIMIT)
    jq[:, WR_IDX] = np.clip(total_r, -WAIST_ROLL_LIMIT, WAIST_ROLL_LIMIT)
    res_p = (total_p - jq[:, WP_IDX]) * RESIDUAL_LEAN_SCALE
    res_r = (total_r - jq[:, WR_IDX]) * RESIDUAL_LEAN_SCALE
    bq_new = np.zeros_like(bq)
    bq_new[:, 1] = np.sin(res_r / 2)
    bq_new[:, 2] = np.sin(res_p / 2)
    bq_new[:, 0] = np.sqrt(np.maximum(1e-9, 1.0 - bq_new[:, 1] ** 2 - bq_new[:, 2] ** 2))
    return jq, bq_new.astype(np.float32)


# クリップ先頭・末尾をアイドルポーズに固定するフェード長（秒）。
# Kimodo のクリップは SONIC の ready ポーズ（肘を曲げて前腕を上げた姿勢）で
# 始まり・終わるため、そのままだと動作のたびに「両腕を上げた姿勢」が見える。
# 境界だけを自然な直立姿勢へ引き戻し、中盤の動作本体は一切変えない。
BOUNDARY_FADE_SEC = 0.5


def _smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _anchor_boundaries(jq, bq):
    """先頭・末尾 BOUNDARY_FADE_SEC を IDLE_POSE / 単位クォータニオンに漸近させる。"""
    T = len(jq)
    fade = min(int(BOUNDARY_FADE_SEC * MOTION_FPS), max(1, T // 3))
    t = np.arange(T, dtype=np.float32)
    w0 = 1.0 - _smoothstep(t / fade)              # 1 → 0 (先頭)
    w1 = 1.0 - _smoothstep((T - 1 - t) / fade)    # 0 → 1 (末尾)
    off0 = jq[0] - IDLE_POSE
    off1 = jq[-1] - IDLE_POSE
    jq = jq - w0[:, None] * off0 - w1[:, None] * off1
    ident = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    qoff0 = bq[0] - ident
    qoff1 = bq[-1] - ident
    bq = bq - w0[:, None] * qoff0 - w1[:, None] * qoff1
    bq /= np.linalg.norm(bq, axis=1, keepdims=True) + 1e-9
    return jq.astype(np.float32), bq.astype(np.float32)


def load_motions(motion_dir, names=None, descs=None):
    """Return {name: {"jq": [T,29] mujoco-order, "bq": [T,4], "dur": sec}}.

    names: optional iterable restricting which motions to load.
    descs: optional {name: description} merged into each entry.
    """
    root = Path(motion_dir)
    library = {}
    wanted = set(names) if names is not None else None
    for sub in sorted(root.iterdir()):
        npz = sub / "sample_1.npz"
        if not sub.is_dir() or not npz.exists():
            continue
        if wanted is not None and sub.name not in wanted:
            continue
        data = np.load(npz)
        jp = data["jp"].astype(np.float32)
        # jp is IsaacLab-ordered: jp_isaac = jp_mujoco[MUJOCO_TO_ISAACLAB],
        # so the inverse permutation recovers MuJoCo order.
        jq = jp[:, ISAAC_INV]
        bq = (data["bq"].astype(np.float32) if "bq" in data
              else np.tile([1.0, 0.0, 0.0, 0.0], (len(jp), 1)).astype(np.float32))
        jq, bq = _transfer_lean_to_waist(jq, bq)
        jq, bq = _anchor_boundaries(jq, bq)
        library[sub.name] = {
            "jq": jq,
            "bq": bq,
            "dur": len(jq) / MOTION_FPS,
            "desc": (descs or {}).get(sub.name, sub.name),
        }
    if wanted is not None:
        missing = wanted - set(library)
        for name in sorted(missing):
            print(f"[motion] 警告: プリセット {name} に対応する npz データがありません")
    return library


def sample_motion(motion, t):
    """Linearly interpolate a clip at time t (seconds). Returns (jq[29], bq[4])."""
    jq, bq = motion["jq"], motion["bq"]
    f = t * MOTION_FPS
    i = int(f)
    if i >= len(jq) - 1:
        return jq[-1], bq[-1]
    a = f - i
    return jq[i] * (1 - a) + jq[i + 1] * a, bq[i] * (1 - a) + bq[i + 1] * a
