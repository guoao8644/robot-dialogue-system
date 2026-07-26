"""PICO VR プラグイン（本体から切り離された追加機能）。

本体プログラムへの接続点はこの attach() 1 つだけ。VR を使わない起動では
このパッケージは import すらされない。

    import plugin
    vr = plugin.attach(model, data)      # 起動時に 1 回
    ...
    vr.tick()                            # ビューアの毎フレーム
    RealtimeDialogue(..., audio_bridge=vr.audio, status_cb=vr.set_status)
"""
import os

import mujoco


def attach(model, data, port=None):
    """VR ブリッジを起動し、アバターの見せ方を VR 用に切り替える。

    - コントローラー 2 本を表示（シーン XML では既定で非表示）
    - 人形（user）を非表示にする（実際の手はコントローラーが示す）
    戻り値の VRBridge は tick() / audio / set_status() を持つ。
    """
    from .vr_server import VRBridge, PORT_DEFAULT

    bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "user")
    user_mid = int(model.body_mocapid[bid]) if bid >= 0 else -1

    _set_body_visible(model, "user", False)          # 人形は出さない
    for hand in ("user_lhand", "user_rhand"):
        _set_body_visible(model, hand, True)         # コントローラーを出す

    bridge = VRBridge(model, data, user_mid=user_mid,
                      port=int(port or os.environ.get("VR_PORT", PORT_DEFAULT)))
    bridge.start()
    print("[vr] VR モード: 人形を隠し、コントローラーのみ表示")
    return bridge


def _set_body_visible(model, body_name, visible):
    bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, body_name)
    if bid < 0:
        return
    for g in range(model.ngeom):
        if model.geom_bodyid[g] == bid:
            model.geom_rgba[g][3] = 1.0 if visible else 0.0
