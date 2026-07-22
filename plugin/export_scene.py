"""Unity クライアント用にシーン情報を JSON へ書き出すツール。

使い方（プロジェクト直下で）:
    python plugin/export_scene.py            # → plugin/scene_geoms.json

出力内容:
  - geoms:        ワールド静止物（壁・棚・商品など）の type/pos/quat/size/rgba
  - robot_bodies: ロボットの全リンク名（VRBridge が毎フレーム位姿を配信する対象）
  - robot_meshes: 各リンクの STL メッシュファイル名（scenes/g1/assets/ にある。
                  Unity へは STL を FBX/OBJ に変換するか AsImpL 等で読み込む）
  - locations:    位置プリセット（案内スポットの表示などに使える）

Unity 側はこの JSON を読んでプリミティブ（Cube/Cylinder/Sphere）を並べれば
MuJoCo と同じ空間になる。座標系の変換は plugin/PROTOCOL.md を参照。
"""
import json
import os
import sys

import mujoco

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import main as app  # noqa: E402  （load_scene を再利用）


def export(scene_name=None, out_path=None):
    app.load_env_file()
    scene_name = scene_name or os.environ.get("SCENE", "store")
    xml, cfg = app.load_scene(scene_name)
    model = mujoco.MjModel.from_xml_path(xml)

    type_names = {0: "plane", 2: "sphere", 3: "capsule", 4: "ellipsoid",
                  5: "cylinder", 6: "box", 7: "mesh"}
    geoms = []
    for g in range(model.ngeom):
        if model.geom_bodyid[g] != 0:
            continue
        geoms.append({
            "name": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, g) or f"geom{g}",
            "type": type_names.get(int(model.geom_type[g]), "other"),
            "pos": [float(v) for v in model.geom_pos[g]],
            "quat": [float(v) for v in model.geom_quat[g]],   # wxyz
            "size": [float(v) for v in model.geom_size[g]],
            "rgba": [float(v) for v in model.geom_rgba[g]],
        })

    robot_bodies = []
    robot_meshes = {}
    for b in range(1, model.nbody):
        if model.body_mocapid[b] >= 0:
            continue
        name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, b)
        robot_bodies.append(name)
        robot_meshes[name] = f"{name}.STL"   # scenes/g1/assets/ の慣例に従う

    data = {
        "scene": scene_name,
        "geoms": geoms,
        "robot_bodies": robot_bodies,
        "robot_meshes": robot_meshes,
        "locations": {k: {"cell": list(v["cell"]), "yaw_deg": v["yaw_deg"],
                          "desc": v["desc"]}
                      for k, v in cfg.LOCATIONS.items()},
    }
    out_path = out_path or os.path.join(BASE_DIR, "plugin", "scene_geoms.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"書き出しました: {out_path}  (geoms={len(geoms)}, robot_bodies={len(robot_bodies)})")


if __name__ == "__main__":
    export(sys.argv[1] if len(sys.argv) > 1 else None)
