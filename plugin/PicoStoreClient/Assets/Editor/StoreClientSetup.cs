using System;
using System.IO;
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine.SceneManagement;
using UnityEngine.SpatialTracking;   // legacy TrackedPoseDriver (com.unity.xr.legacyinputhelpers)

// scene_geoms.json（python plugin/export_scene.py が生成、Assets/Models/ に置く）の形式
[Serializable] public class SceneGeom { public string name; public string type; public float[] pos; public float[] quat; public float[] size; public float[] rgba; }
[Serializable] public class SceneData { public string scene; public SceneGeom[] geoms; public string[] robot_bodies; }

// ワンクリックセットアップ: 店舗 VR シーンを構築して Android APK を出す。
// メニュー: Tools > Store VR。バッチ: -executeMethod StoreClientSetup.BatchBuild
public static class StoreClientSetup
{
    const string SCENE_PATH = "Assets/Scenes/StoreClient.unity";
    const string GEOMS_PATH = "Assets/Models/scene_geoms.json";
    const string APK_PATH = "Builds/RobotStoreVR.apk";
    const int SOLID_LAYER = 8;

    [MenuItem("Tools/Store VR/0. Build Everything (scene + world + APK)")]
    public static void BuildEverything()
    {
        Setup();
        BuildWorld();
        BuildAPK();
    }

    // バッチモード用（Unity -batchmode -executeMethod StoreClientSetup.BatchBuild -quit）
    public static void BatchBuild()
    {
        BuildEverything();
    }

    [MenuItem("Tools/Store VR/1. Setup Scene")]
    public static void Setup()
    {
        Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

        // --- VR カメラリグ ---
        var origin = new GameObject("XR Origin");
        var offset = new GameObject("Camera Offset"); offset.transform.SetParent(origin.transform);
        var camGO = new GameObject("Main Camera"); camGO.transform.SetParent(offset.transform);
        camGO.tag = "MainCamera";
        var cam = camGO.AddComponent<Camera>();
        cam.clearFlags = CameraClearFlags.Skybox; cam.nearClipPlane = 0.05f;
        camGO.AddComponent<AudioListener>();
        var tpd = camGO.AddComponent<TrackedPoseDriver>();
        tpd.SetPoseSource(TrackedPoseDriver.DeviceType.GenericXRDevice, TrackedPoseDriver.TrackedPose.Center);
        tpd.trackingType = TrackedPoseDriver.TrackingType.RotationAndPosition;
        tpd.updateType = TrackedPoseDriver.UpdateType.UpdateAndBeforeRender;

        // --- 照明（店内: 柔らかい環境光 + 天井方向からのライト） ---
        RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
        RenderSettings.ambientLight = new Color(0.42f, 0.42f, 0.45f);
        var lightGO = new GameObject("Directional Light");
        var light = lightGO.AddComponent<Light>();
        light.type = LightType.Directional; light.intensity = 1.0f;
        lightGO.transform.rotation = Quaternion.Euler(60, -35, 0);

        // --- ModelsRoot + クライアント ---
        var modelsRoot = new GameObject("ModelsRoot");
        var clientGO = new GameObject("StoreVrClient");
        var vc = clientGO.AddComponent<StoreVrClient>();
        vc.serverIp = "auto"; vc.device = "pico"; vc.localPort = 9102;
        vc.modelsRoot = modelsRoot.transform; vc.hmdCamera = cam;

        Directory.CreateDirectory("Assets/Scenes");
        EditorSceneManager.MarkSceneDirty(scene);
        EditorSceneManager.SaveScene(scene, SCENE_PATH);

        EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(SCENE_PATH, true) };
        PlayerSettings.SetScriptingBackend(BuildTargetGroup.Android, ScriptingImplementation.IL2CPP);
        PlayerSettings.Android.targetArchitectures = AndroidArchitecture.ARM64;
        PlayerSettings.Android.minSdkVersion = AndroidSdkVersions.AndroidApiLevel29;
        PlayerSettings.SetApplicationIdentifier(BuildTargetGroup.Android, "com.demo.robotstorevr");
        PlayerSettings.productName = "RobotStoreVR";
        Debug.Log("[StoreClientSetup] Scene + build settings done.");
    }

    [MenuItem("Tools/Store VR/2. Place Store + G1")]
    public static void BuildWorld()
    {
        Scene scene = EditorSceneManager.OpenScene(SCENE_PATH);
        var modelsRoot = GameObject.Find("ModelsRoot");
        if (modelsRoot == null) { Debug.LogError("[StoreClientSetup] Run '1. Setup Scene' first."); return; }

        for (int i = modelsRoot.transform.childCount - 1; i >= 0; i--)
            UnityEngine.Object.DestroyImmediate(modelsRoot.transform.GetChild(i).gameObject);
        var oldEnv = GameObject.Find("StoreEnv"); if (oldEnv) UnityEngine.Object.DestroyImmediate(oldEnv);

        BuildEnv();

        // G1 ロボット（glb ノード名 g1_<link> がサーバーのボディ名と一致）
        var g1Prefab = AssetDatabase.LoadAssetAtPath<GameObject>("Assets/Models/g1.glb");
        if (g1Prefab)
        {
            var g = (GameObject)PrefabUtility.InstantiatePrefab(g1Prefab);
            g.name = "G1"; g.transform.SetParent(modelsRoot.transform);
            g.transform.localPosition = Vector3.zero;
        }
        else Debug.LogError("[StoreClientSetup] g1.glb not imported (glTFast).");

        EditorSceneManager.MarkSceneDirty(scene);
        EditorSceneManager.SaveScene(scene);
        Debug.Log("[StoreClientSetup] Store + G1 placed.");
    }

    // 店舗環境: scene_geoms.json から Unity プリミティブを生成（CoordConvert で mj → Unity）
    static void BuildEnv()
    {
        string path = Path.Combine(Application.dataPath, "Models/scene_geoms.json");
        if (!File.Exists(path))
        {
            Debug.LogError("[StoreClientSetup] " + path + " がありません。" +
                           "python plugin/export_scene.py を実行して Assets/Models/ にコピーしてください。");
            return;
        }
        SceneData data = JsonUtility.FromJson<SceneData>(File.ReadAllText(path));
        var envRoot = new GameObject("StoreEnv");
        int built = 0;

        foreach (SceneGeom g in data.geoms)
        {
            if (g == null || g.type == null) continue;
            GameObject go = null;
            Vector3 pos = CoordConvert.Pos(g.pos[0], g.pos[1], g.pos[2]);
            Quaternion rot = CoordConvert.Quat(g.quat[0], g.quat[1], g.quat[2], g.quat[3]);
            bool solid = g.name.StartsWith("wall") || g.name.StartsWith("shelf") ||
                         g.name.StartsWith("counter") || g.name.StartsWith("register");

            switch (g.type)
            {
                case "plane":   // 床: 大きな薄い箱（±20m）
                    go = GameObject.CreatePrimitive(PrimitiveType.Cube);
                    go.transform.localScale = new Vector3(40f, 0.02f, 40f);
                    pos = new Vector3(0f, -0.01f, 4f);
                    rot = Quaternion.identity;
                    break;
                case "box":
                    go = GameObject.CreatePrimitive(PrimitiveType.Cube);
                    go.transform.localScale = new Vector3(g.size[0] * 2f, g.size[1] * 2f, g.size[2] * 2f);
                    break;
                case "cylinder":   // mj: 軸=ローカルZ, size=(r, hh) → Unity: 軸=ローカルY
                    go = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
                    go.transform.localScale = new Vector3(g.size[0] * 2f, g.size[1], g.size[0] * 2f);
                    break;
                case "sphere":
                    go = GameObject.CreatePrimitive(PrimitiveType.Sphere);
                    go.transform.localScale = Vector3.one * (g.size[0] * 2f);
                    break;
                default:
                    continue;
            }
            go.name = string.IsNullOrEmpty(g.name) ? g.type : g.name;
            go.transform.SetParent(envRoot.transform);
            go.transform.position = pos;
            go.transform.rotation = rot;

            // マテリアル: mj の rgba（VR では壁も不透明にする）
            var mr = go.GetComponent<MeshRenderer>();
            var mat = new Material(Shader.Find("Standard"));
            Color c = (g.rgba != null && g.rgba.Length >= 3)
                ? new Color(g.rgba[0], g.rgba[1], g.rgba[2], 1f) : Color.gray;
            if (g.type == "plane") c = new Color(0.23f, 0.19f, 0.15f);
            mat.color = c;
            mat.SetFloat("_Glossiness", 0.15f);
            mr.sharedMaterial = mat;

            // 当たり判定: 壁・棚・カウンターだけ SOLID_LAYER（プッシュバック対象）。
            // グリッドマーカーや商品などの装飾はコライダーを外す
            if (solid)
            {
                go.layer = SOLID_LAYER;
            }
            else if (g.type == "plane")
            {
                UnityEngine.Object.DestroyImmediate(go.GetComponent<Collider>());
            }
            else
            {
                var col = go.GetComponent<Collider>();
                if (col != null) UnityEngine.Object.DestroyImmediate(col);
                if (g.name.StartsWith("grid_"))
                {
                    mr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
                    mat.color = new Color(c.r, c.g, c.b, 1f) * 0.9f;
                }
            }
            built++;
        }
        Debug.Log($"[StoreClientSetup] environment: {built} geoms built.");
    }

    [MenuItem("Tools/Store VR/3. Build APK")]
    public static void BuildAPK()
    {
        EditorUserBuildSettings.SwitchActiveBuildTarget(BuildTargetGroup.Android, BuildTarget.Android);
        Directory.CreateDirectory("Builds");
        var opts = new BuildPlayerOptions
        {
            scenes = new[] { SCENE_PATH },
            locationPathName = APK_PATH,
            target = BuildTarget.Android,
            options = BuildOptions.None
        };
        var report = BuildPipeline.BuildPlayer(opts);
        Debug.Log("[StoreClientSetup] Build: " + report.summary.result + " -> " + APK_PATH +
                  " (" + report.summary.totalSize + " bytes)");
        if (report.summary.result != UnityEditor.Build.Reporting.BuildResult.Succeeded)
            EditorApplication.Exit(1);
    }
}
