"""G1 のキネマティック制御コントローラ。

ロボットの姿勢（ベース xy/yaw + 29 関節）とアクションキューを管理する。
ビューアの毎フレーム step(dt) が現在のアクションを進め、結果を
MuJoCo の qpos に書き込む:

    qpos[0:3]  ベース位置          qpos[3:7]  ベースクォータニオン (wxyz)
    qpos[7:36] 29 関節（MuJoCo XML 順）

アクション（すべて純キネマティック。物理制御は使わない教育用設計）:
  GestureAction  — Kimodo モーションクリップの再生（上半身 + 体幹姿勢）
  SequenceAction — グリッドナビゲーション: 旋回 → 直線歩行 → 最終旋回
  WalkSegment    — 「3歩前へ」のような相対移動にも使う直線歩行
  TurnAction     — その場旋回

スレッド安全性: command_* は対話スレッドから呼ばれてもよい。アクション
キューはロックで保護され、step() はビューアスレッドからのみ呼ばれる。

位置プリセットとグリッドはシーンごとに異なるため、コンストラクタで
scenes/<シーン名>/config.py の LOCATIONS / GRID_CELLS を受け取る。
"""
import math
import threading
from collections import deque

import numpy as np

from .motion_lib import load_motions, sample_motion, IDLE_POSE
from .presets import MOTIONS, motion_descriptions
from lang import tr, desc as loc_desc

# ── constants ─────────────────────────────────────────────────
# 脚の寸法は g1.xml の "stand" キーフレームで FK 実測した値。ここがずれると
# 脚が伸び切ったまま足が地面に届かず、歩行中に足が床にめり込む／浮く。
STAND_Z = 0.793          # pelvis height of the "stand" keyframe
THIGH = SHIN = 0.3271    # 股→足首の全伸長 0.6542m の半分（実測上ほぼ等長）
HIP_DZ, FOOT_Z = 0.103, 0.0331   # 骨盤→股関節の落差 / 接地時の足首フレーム高
LEG_REACH = THIGH + SHIN - 0.012   # 完全伸展は避ける（膝を少し残す）
ANKLE_PITCH_MIN, ANKLE_PITCH_MAX = -0.87, 0.52   # g1.xml の足首ピッチ可動域
WALK_SPEED = 0.7         # m/s
STRIDE = 0.3             # m per footstep (small steps look calmer indoors)
TURN_RATE = 2.2          # rad/s (turn in place)
FACE_RATE = 1.3          # rad/s（待機中に相手の方へ向き直る速さ）
FACE_DEADZONE = math.radians(12)   # この範囲内なら向き直らない（小刻みな揺れ防止）
BLEND_T = 0.30           # s, blend into a gesture / out of an action
STEP_LEN_CMD = 0.35      # m per "step" for walk_command forward/backward
TURN_STEP_CMD = math.radians(20)  # per "step" for turn_left/right

# joint indices (MuJoCo XML order)
LHP, LHR, LHY, LK, LAP, LAR = 0, 1, 2, 3, 4, 5
RHP, RHR, RHY, RK, RAP, RAR = 6, 7, 8, 9, 10, 11
WY, WR, WP = 12, 13, 14
LSP, LSR, LSY, LE = 15, 16, 17, 18
RSP, RSR, RSY, RE = 22, 23, 24, 25

UPPER = list(range(12, 29))   # waist + arms: replayed from motion clips
IDLE = IDLE_POSE.astype(float).copy()   # arms hanging naturally (shared with motion_lib)


def smoothstep(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def yaw_quat(yaw):
    return np.array([math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)])


def quat_mul(a, b):
    w0, x0, y0, z0 = a
    w1, x1, y1, z1 = b
    return np.array([
        w0 * w1 - x0 * x1 - y0 * y1 - z0 * z1,
        w0 * x1 + x0 * w1 + y0 * z1 - z0 * y1,
        w0 * y1 - x0 * z1 + y0 * w1 + z0 * x1,
        w0 * z1 + x0 * y1 - y0 * x1 + z0 * w1,
    ])


def ang_diff(target, source):
    """Shortest signed angle from source to target."""
    return (target - source + math.pi) % (2 * math.pi) - math.pi


def quat_rot(q, v):
    """Rotate vector v by quaternion q (wxyz)."""
    w, x, y, z = q
    vx, vy, vz = v
    return np.array([
        (1 - 2 * (y * y + z * z)) * vx + 2 * (x * y - w * z) * vy + 2 * (x * z + w * y) * vz,
        2 * (x * y + w * z) * vx + (1 - 2 * (x * x + z * z)) * vy + 2 * (y * z - w * x) * vz,
        2 * (x * z - w * y) * vx + 2 * (y * z + w * x) * vy + (1 - 2 * (x * x + y * y)) * vz,
    ])


def leg_ik(s, h):
    """矢状面での 2 リンク脚の逆運動学。
    s: 股関節から見た足の前後オフセット（+ が前）、h: 足首より上の股関節の高さ。
    戻り値は (hip_pitch, knee, ankle_pitch)。

    G1 の符号の約束（g1.xml を FK 実測して確認したもの）:
      - hip_pitch / knee を **正**にすると足は **後ろ** へ動く
      - 足の前後傾 = hip_pitch + knee + ankle_pitch
    つまり足を前に出すときの股関節角は負になる。ここを取り違えると、
    前進と後退で脚の形が非対称になり、足が床にめり込んだり宙に浮いたりする。
    """
    r = min(math.hypot(s, h), LEG_REACH)
    # 膝（余弦定理）。膝 0 = 脚がまっすぐ伸びた状態。
    knee = math.acos(max(-1.0, min(1.0, (r**2 - THIGH**2 - SHIN**2) / (2 * THIGH * SHIN))))
    # 股関節 = 脚全体の向き − 大腿と脚全体のなす角
    hip = math.atan2(-s, h) - math.atan2(SHIN * math.sin(knee),
                                         THIGH + SHIN * math.cos(knee))
    # 足裏を水平に保つ足首角。可動域を超える分は諦めて足を傾ける
    # （遊脚を高く上げたときに起きる。空中の足なので不自然には見えない）。
    ankle = min(ANKLE_PITCH_MAX, max(ANKLE_PITCH_MIN, -(hip + knee)))
    return hip, knee, ankle


def standing_legs(joints):
    """Straight standing legs (all leg joints zero, same as the keyframe)."""
    joints[LHP:LAR + 1] = 0.0
    joints[RHP:RAR + 1] = 0.0


# ── actions ───────────────────────────────────────────────────

class GestureAction:
    def __init__(self, name, motion):
        self.name = name
        self.motion = motion
        self.t = 0.0
        self.start_joints = None
        self.start_quat = None

    def step(self, st, dt):
        if self.start_joints is None:
            self.start_joints = st.joints.copy()
            self.start_quat = st.extra_quat.copy()
        self.t += dt
        jq, bq = sample_motion(self.motion, self.t)
        target = st.joints.copy()
        target[UPPER] = jq[UPPER]
        standing_legs(target)
        # blend in from whatever pose we were in
        a = smoothstep(self.t / BLEND_T)
        st.joints = self.start_joints * (1 - a) + target * a
        st.extra_quat = self.start_quat * (1 - a) + bq * a
        st.extra_quat /= np.linalg.norm(st.extra_quat) + 1e-9
        return self.t >= self.motion["dur"]

    def describe(self):
        return f"gesture:{self.name}"


class TurnAction:
    def __init__(self, target_yaw):
        self.target = target_yaw
        self.y0 = None
        self.t = 0.0
        self.dur = None

    def step(self, st, dt):
        if self.y0 is None:
            self.y0 = st.yaw
            self.dur = max(0.25, abs(ang_diff(self.target, self.y0)) / TURN_RATE)
        self.t += dt
        a = smoothstep(self.t / self.dur)
        st.yaw = self.y0 + ang_diff(self.target, self.y0) * a
        # small shuffle bob so the turn doesn't look like sliding on ice
        st.z_off = 0.008 * abs(math.sin(2 * math.pi * 2.0 * self.t))
        blend_to_idle(st, dt)
        return self.t >= self.dur

    def describe(self):
        return "turn"


class WalkSegment:
    """Straight-line walk from the robot's current position to `target`.
    If `face` is None the robot faces its travel direction; otherwise it keeps
    the given yaw (used for walking backward)."""

    def __init__(self, target, face=None):
        self.target = np.asarray(target, dtype=float)
        self.face = face
        self.init = False

    def _setup(self, st):
        self.p0 = st.pos.copy()
        delta = self.target - self.p0
        self.D = float(np.linalg.norm(delta))
        self.heading = math.atan2(delta[1], delta[0]) if self.D > 1e-6 else st.yaw
        self.dur = max(0.4, self.D / WALK_SPEED)
        self.n_steps = max(2, round(self.D / STRIDE))
        self.Ts = self.dur / self.n_steps
        self.foot_marks = [k * self.D / self.n_steps for k in range(self.n_steps + 1)]
        self.t = 0.0
        self.start_joints = st.joints.copy()
        # walking backward = keep facing, negate sagittal foot offsets
        self.sign = 1.0
        if self.face is not None and abs(ang_diff(self.heading, self.face)) > math.pi / 2:
            self.sign = -1.0
        self.init = True

    def _foot(self, which, t):
        """Arc-length position + lift of one foot at time t (v17-style gait)."""
        k = min(int(t / self.Ts), self.n_steps - 1)
        frac = (t - k * self.Ts) / self.Ts
        swing = (which == "L" and k % 2 == 1) or (which == "R" and k % 2 == 0)
        if not swing:
            return self.foot_marks[k], 0.0
        prev = self.foot_marks[max(0, k - 1)]
        nxt = self.foot_marks[min(self.n_steps, k + 1)]
        return prev + (nxt - prev) * (0.5 - 0.5 * math.cos(math.pi * frac)), 0.05 * math.sin(math.pi * frac)

    def step(self, st, dt):
        if not self.init:
            self._setup(st)
        if self.D < 1e-4:
            return True
        self.t = min(self.t + dt, self.dur)
        arc = self.D * (self.t / self.dur)
        st.pos = self.p0 + (self.target - self.p0) * (arc / self.D)
        st.yaw = self.heading if self.face is None else self.face
        phase = 2 * math.pi * (self.t / self.Ts)
        st.z_off = -0.009 + 0.009 * math.cos(phase)

        joints = IDLE.copy()
        hip_h = STAND_Z + st.z_off - HIP_DZ
        for which, HP, KN, AN in (("L", LHP, LK, LAP), ("R", RHP, RK, RAP)):
            foot_arc, lift = self._foot(which, self.t)
            s = self.sign * (foot_arc - arc)
            hip, knee, ankle = leg_ik(s, hip_h - (FOOT_Z + lift))
            joints[HP], joints[KN], joints[AN] = hip, knee, ankle
        # arm swing around the natural hanging pose (elbow ~1.1 = forearm down)
        joints[LSP] = 0.2 + 0.25 * math.sin(phase + math.pi)
        joints[RSP] = 0.2 + 0.25 * math.sin(phase)
        joints[LE] = joints[RE] = 1.1
        joints[WY] = 0.05 * math.sin(phase + math.pi)

        a = smoothstep(self.t / BLEND_T)
        st.joints = self.start_joints * (1 - a) + joints * a
        decay_extra_quat(st, dt)
        return self.t >= self.dur

    def describe(self):
        return "walk"


class SequenceAction:
    """Runs a list of sub-actions in order (turn → walk → … → final turn)."""

    def __init__(self, label, actions):
        self.label = label
        self.actions = deque(actions)

    def step(self, st, dt):
        while self.actions:
            if not self.actions[0].step(st, dt):
                return False
            self.actions.popleft()
        return True

    def describe(self):
        return self.label


# ── idle helpers ──────────────────────────────────────────────

def blend_to_idle(st, dt, breathe_t=0.0):
    """Ease joints toward the idle pose (used when no gesture is active)."""
    target = IDLE.copy()
    standing_legs(target)
    target[LSP] += 0.02 * math.sin(2 * math.pi * 0.25 * breathe_t)
    target[RSP] += 0.02 * math.sin(2 * math.pi * 0.25 * breathe_t + 0.6)
    k = 1.0 - math.exp(-dt / 0.25)
    st.joints += (target - st.joints) * k
    decay_extra_quat(st, dt)


def decay_extra_quat(st, dt):
    k = 1.0 - math.exp(-dt / 0.2)
    st.extra_quat += (np.array([1.0, 0.0, 0.0, 0.0]) - st.extra_quat) * k
    st.extra_quat /= np.linalg.norm(st.extra_quat) + 1e-9


# ── state + controller ────────────────────────────────────────

class RobotState:
    def __init__(self):
        self.pos = np.zeros(2)
        self.yaw = 0.0
        self.z_off = 0.0
        self.joints = IDLE.copy()
        standing_legs(self.joints)
        self.extra_quat = np.array([1.0, 0.0, 0.0, 0.0])


class RobotController:
    def __init__(self, motion_dir, locations, grid_cells,
                 walk_bounds=((-1.3, 1.3), (-0.6, 6.5)), start=None):
        self.motions = load_motions(motion_dir, names=MOTIONS.keys(), descs=motion_descriptions())
        self.locations = locations
        self.grid_cells = set(grid_cells)
        self.walk_bounds = walk_bounds
        self.state = RobotState()
        if start is not None:
            self.state.pos[:] = start[0], start[1]
            self.state.yaw = math.radians(start[2])
        self._queue = deque()
        self._lock = threading.Lock()
        self._time = 0.0
        # 対話相手（人間モデル）のワールド座標。ビューア側から毎フレーム更新される。
        # 実機のロボットが人の方を向くのと同じで、待機中は自動的にこちらを向く。
        self.user_pos = None
        print(tr(f"[robot] 動作プリセット: {len(self.motions)} 個 / 位置プリセット: {len(locations)} 個",
                 f"[robot] {len(self.motions)} motion presets / {len(locations)} location presets"))

    # ── called from the viewer thread ──
    def step(self, dt):
        self._time += dt
        st = self.state
        st.z_off = 0.0
        with self._lock:
            action = self._queue[0] if self._queue else None
        if action is not None:
            done = action.step(st, dt)
            if done:
                with self._lock:
                    if self._queue and self._queue[0] is action:
                        self._queue.popleft()
        else:
            st.z_off = 0.005 * math.sin(2 * math.pi * 0.25 * self._time)
            blend_to_idle(st, dt, breathe_t=self._time)
            self._face_user(st, dt)

    def _nearest_location(self, xy):
        """与えた座標に最も近い位置プリセット名を返す。"""
        return min(
            self.locations.items(),
            key=lambda kv: (kv[1]["cell"][0] - xy[0]) ** 2 + (kv[1]["cell"][1] - xy[1]) ** 2,
        )[0]

    def _face_user(self, st, dt):
        """待機中に対話相手の方へゆっくり向き直る（移動・動作中は何もしない）。"""
        if self.user_pos is None:
            return
        dx = float(self.user_pos[0]) - st.pos[0]
        dy = float(self.user_pos[1]) - st.pos[1]
        if dx * dx + dy * dy < 0.09:          # 30cm 以内は方位が定まらないので無視
            return
        diff = ang_diff(math.atan2(dy, dx), st.yaw)
        if abs(diff) < FACE_DEADZONE:
            return
        step = min(abs(diff), FACE_RATE * dt)
        st.yaw += math.copysign(step, diff)

    def set_user_pos(self, xy):
        """対話相手の位置を更新する（ビューアのループから毎フレーム呼ばれる）。"""
        self.user_pos = (float(xy[0]), float(xy[1]))

    def user_bearing(self):
        """相手が今どちら側にいるかを現在の言語で返す（get_status 用）。

        ここの言い回しはプロンプト（prompt.txt / prompt_en.txt）にも書いてあるので、
        変えるときは両方をそろえること。"""
        if self.user_pos is None:
            return None
        with self._lock:
            pos, yaw = self.state.pos.copy(), self.state.yaw
        dx, dy = float(self.user_pos[0]) - pos[0], float(self.user_pos[1]) - pos[1]
        if dx * dx + dy * dy < 0.09:
            return tr("目の前", "right next to you")
        deg = math.degrees(ang_diff(math.atan2(dy, dx), yaw))
        if abs(deg) <= 30:
            return tr("正面", "in front")
        if abs(deg) >= 150:
            return tr("真後ろ", "directly behind")
        if deg > 0:
            return tr("左手側", "to your left")
        return tr("右手側", "to your right")

    def write_qpos(self, qpos):
        st = self.state
        quat = quat_mul(yaw_quat(st.yaw), st.extra_quat)
        # モーションの体幹姿勢 (extra_quat) は骨盤ではなく「足元」を支点に回す。
        # 骨盤を支点に回すとお辞儀などで両足が地面から浮いてしまう
        # （前傾 14° で約 2cm 浮く）。足元アンカーからの回転オフセットで
        # 骨盤位置を求め、足首を逆方向に曲げて足裏を接地させ続ける。
        h = STAND_Z + st.z_off
        off = quat_rot(quat, np.array([0.0, 0.0, h]))
        qpos[0] = st.pos[0] + off[0]
        qpos[1] = st.pos[1] + off[1]
        qpos[2] = off[2]
        qpos[3:7] = quat
        joints = st.joints.copy()
        pitch = 2.0 * float(st.extra_quat[2])   # 小角近似
        roll = 2.0 * float(st.extra_quat[1])
        for AP, AR in ((LAP, LAR), (RAP, RAR)):
            joints[AP] -= pitch
            joints[AR] -= roll
        qpos[7:36] = joints

    # ── commands (thread-safe, called from dialogue / text thread) ──
    def command_motion(self, name):
        if name not in self.motions:
            return {"ok": False, "error": tr(f"不明な動作: {name}", f"unknown motion: {name}")}
        with self._lock:
            # gestures replace any queued gesture but never interrupt movement
            if self._queue and not isinstance(self._queue[0], GestureAction):
                return {"ok": False, "error": tr("移動中のため動作できません",
                                                 "cannot gesture while moving")}
            self._queue.clear()
            self._queue.append(GestureAction(name, self.motions[name]))
        print(tr("[robot] 動作", "[robot] motion") + f" → {name} ({motion_descriptions().get(name, '')})")
        return {"ok": True, "motion": name, "duration_sec": round(self.motions[name]["dur"], 1)}

    def command_move_to(self, location):
        if location not in self.locations:
            return {"ok": False, "error": tr(f"不明な位置: {location}", f"unknown location: {location}")}
        loc = self.locations[location]
        goal_cell = loc["cell"]
        with self._lock:
            start = self.state.pos.copy()
        path = plan_grid_path(start, goal_cell, self.grid_cells)
        if path is None:
            return {"ok": False, "error": tr("経路が見つかりません", "no path found")}
        actions = []
        pos = start
        for wp in path:
            wp = np.asarray(wp, dtype=float)
            if np.linalg.norm(wp - pos) < 0.05:
                continue
            heading = math.atan2(wp[1] - pos[1], wp[0] - pos[0])
            actions.append(TurnAction(heading))
            actions.append(WalkSegment(wp))
            pos = wp
        actions.append(TurnAction(math.radians(loc["yaw_deg"])))
        # 到着までの目安時間（歩行距離 + 旋回回数から概算。GPT に返す）
        dist = 0.0
        prev = start
        for wp in path:
            wp = np.asarray(wp, dtype=float)
            dist += float(np.linalg.norm(wp - prev))
            prev = wp
        eta = round(dist / WALK_SPEED + 0.7 * (len(path) + 1), 1)
        with self._lock:
            self._queue.clear()
            self._queue.append(SequenceAction(f"move_to:{location}", actions))
        print(tr(f"[robot] 移動 → {location} ({loc_desc(loc)})、経由点 {len(path)} 個、約 {eta} 秒",
                 f"[robot] move → {location} ({loc_desc(loc)}), {len(path)} waypoint(s), about {eta} s"))
        return {"ok": True, "moving_to": location, "eta_sec": eta}

    def command_come_to_user(self):
        """対話相手のそばまで歩いて行く（プリセット位置ではない任意の場所）。

        相手に重ならないよう、相手から 0.9m 以上離れたグリッドマスのうち
        最も近いものを目的地にする。到着後は相手の方を向く（待機中の自動追従）。
        """
        if self.user_pos is None:
            return {"ok": False, "error": tr("相手の位置が分かりません",
                                             "the other person's position is unknown")}
        ux, uy = self.user_pos
        with self._lock:
            start = self.state.pos.copy()
        cands = sorted(self.grid_cells, key=lambda c: (c[0] - ux) ** 2 + (c[1] - uy) ** 2)
        goal = next((c for c in cands
                     if math.hypot(c[0] - ux, c[1] - uy) >= 0.9), None)
        if goal is None:
            return {"ok": False, "error": tr("近づける場所がありません",
                                             "there is no free spot near them to walk to")}
        if math.hypot(start[0] - ux, start[1] - uy) < 1.4:
            return {"ok": True, "already_near": True, "eta_sec": 0,
                    "note": tr("すでに相手のすぐそばにいます。移動は不要です。",
                               "You are already right next to them. No need to move.")}
        path = plan_grid_path(start, goal, self.grid_cells)
        if path is None:
            return {"ok": False, "error": tr("経路が見つかりません", "no path found")}
        actions, pos, dist, prev = [], start, 0.0, start
        for wp in path:
            wp = np.asarray(wp, dtype=float)
            if np.linalg.norm(wp - pos) < 0.05:
                continue
            actions.append(TurnAction(math.atan2(wp[1] - pos[1], wp[0] - pos[0])))
            actions.append(WalkSegment(wp))
            pos = wp
            dist += float(np.linalg.norm(wp - prev)); prev = wp
        actions.append(TurnAction(math.atan2(uy - pos[1], ux - pos[0])))
        eta = round(dist / WALK_SPEED + 0.7 * (len(path) + 1), 1)
        with self._lock:
            self._queue.clear()
            self._queue.append(SequenceAction("come_to_user", actions))
        near = self._nearest_location(goal)
        print(tr(f"[robot] 移動 → 部長のそば（{near} 付近）、約 {eta} 秒",
                 f"[robot] move → next to the manager (near {near}), about {eta} s"))
        return {"ok": True, "moving_to": tr("部長のそば", "next to the manager"),
                "near_location": near, "eta_sec": eta}

    def command_walk(self, direction, steps=1):
        steps = max(1, min(10, int(steps)))
        with self._lock:
            pos = self.state.pos.copy()
            yaw = self.state.yaw
        if direction == "stop":
            return self.command_stop()
        if direction in ("turn_left", "turn_right"):
            sgn = 1.0 if direction == "turn_left" else -1.0
            action = TurnAction(yaw + sgn * TURN_STEP_CMD * steps)
        elif direction in ("forward", "backward"):
            sgn = 1.0 if direction == "forward" else -1.0
            target = pos + sgn * STEP_LEN_CMD * steps * np.array([math.cos(yaw), math.sin(yaw)])
            target[0] = np.clip(target[0], *self.walk_bounds[0])
            target[1] = np.clip(target[1], *self.walk_bounds[1])
            action = WalkSegment(target, face=yaw)
        else:
            return {"ok": False, "error": tr(f"不明な方向: {direction}", f"unknown direction: {direction}")}
        with self._lock:
            self._queue.clear()
            self._queue.append(action)
        print(tr("[robot] 歩行", "[robot] walk") + f" → {direction} x{steps}")
        return {"ok": True, "direction": direction, "steps": steps}

    def command_stop(self):
        with self._lock:
            self._queue.clear()
        print(tr("[robot] 停止", "[robot] stop"))
        return {"ok": True, "stopped": True}

    def stop_gesture(self):
        """Abort a playing gesture (e.g. when the user starts speaking)."""
        with self._lock:
            if self._queue and isinstance(self._queue[0], GestureAction):
                self._queue.clear()

    def status(self):
        with self._lock:
            pos = self.state.pos.copy()
            yaw = self.state.yaw
            action = self._queue[0].describe() if self._queue else "idle"
        nearest = self._nearest_location(pos)
        out = {
            "position": [round(float(pos[0]), 2), round(float(pos[1]), 2)],
            "yaw_deg": round(math.degrees(yaw) % 360, 0),
            "nearest_location": nearest,
            "current_action": action,
        }
        bearing = self.user_bearing()
        if bearing is not None:
            out["user_direction"] = bearing
            out["user_distance_m"] = round(float(math.hypot(
                self.user_pos[0] - pos[0], self.user_pos[1] - pos[1])), 1)
            # 「ここ」「そこ」を解決するには、部長が今どの売り場の前にいるかが要る
            out["user_nearest_location"] = self._nearest_location(self.user_pos)
        return out


# ── grid path planning (BFS over the reference store grid) ────

def nearest_cell(pos, grid_cells):
    return min(grid_cells, key=lambda c: (c[0] - pos[0]) ** 2 + (c[1] - pos[1]) ** 2)


def plan_grid_path(start_pos, goal_cell, grid_cells):
    """4近傍グリッド上の BFS。共線区間をまとめたワールド座標の
    ウェイポイント列 [ (x,y), ... ] を返す（末尾は goal_cell）。"""
    start_cell = nearest_cell(start_pos, grid_cells)
    if goal_cell not in grid_cells:
        return None
    if start_cell == goal_cell:
        return [goal_cell]
    frontier = deque([start_cell])
    came = {start_cell: None}
    while frontier:
        cur = frontier.popleft()
        if cur == goal_cell:
            break
        x, y = cur
        for nxt in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if nxt in grid_cells and nxt not in came:
                came[nxt] = cur
                frontier.append(nxt)
    if goal_cell not in came:
        return None
    cells = [goal_cell]
    while came[cells[-1]] is not None:
        cells.append(came[cells[-1]])
    cells.reverse()
    # merge collinear runs so the robot walks long straight segments
    merged = [cells[0]]
    for i in range(1, len(cells) - 1):
        d0 = (cells[i][0] - merged[-1][0], cells[i][1] - merged[-1][1])
        d1 = (cells[i + 1][0] - cells[i][0], cells[i + 1][1] - cells[i][1])
        cross = d0[0] * d1[1] - d0[1] * d1[0]
        if cross != 0:
            merged.append(cells[i])
    merged.append(cells[-1])
    if len(merged) > 1 and merged[0] == nearest_cell(start_pos, grid_cells):
        # keep the first waypoint only if we are not already on it
        sx, sy = start_pos
        if (merged[0][0] - sx) ** 2 + (merged[0][1] - sy) ** 2 < 0.05 ** 2:
            merged = merged[1:]
    return merged
