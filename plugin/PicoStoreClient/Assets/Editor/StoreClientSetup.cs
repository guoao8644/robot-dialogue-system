using System;
using System.IO;
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine.SceneManagement;
using UnityEngine.SpatialTracking;   // legacy TrackedPoseDriver (com.unity.xr.legacyinputhelpers)
using Unity.XR.PXR;                  // PXR_ControllerLoader（公式コントローラーモデル）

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

        // --- 手（公式コントローラーモデル）: PXR_ControllerLoader が
        //     OpenXRExtensions.GetControllerType() で機種を判定し、
        //     対応するモデル（PICO 4 Ultra なら手付きモデル）を実行時に生成する ---
        CreateHand(offset.transform, "HandL", true);
        CreateHand(offset.transform, "HandR", false);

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

    const string PXR_MODELS = "Packages/com.unity.xr.openxr.picoxr/Assets/Resources/Controller/";

    static GameObject LoadCtrlModel(string file)
    {
        var go = AssetDatabase.LoadAssetAtPath<GameObject>(PXR_MODELS + file + ".prefab");
        if (go == null) Debug.LogWarning("[StoreClientSetup] controller model not found: " + file);
        return go;
    }

    // XR セッション空間（Camera Offset）の子として手を作る。位置・回転は
    // StoreVrClient がコントローラー姿勢で毎フレーム更新する
    static void CreateHand(Transform parent, string name, bool isLeft)
    {
        var hand = new GameObject(name);
        hand.transform.SetParent(parent, false);
        var loader = hand.AddComponent<PXR_ControllerLoader>();

        // 機種別モデル。PICO 4 Ultra は手付き（トリガー/グリップで指が動く）
        var so = new SerializedObject(loader);
        so.FindProperty("Lefthand").boolValue = isLeft;
        so.FindProperty("neo3L").objectReferenceValue = LoadCtrlModel("Neo 3 L");
        so.FindProperty("neo3R").objectReferenceValue = LoadCtrlModel("Neo 3 R");
        so.FindProperty("PICO_4L").objectReferenceValue = LoadCtrlModel("PICO 4 L");
        so.FindProperty("PICO_4R").objectReferenceValue = LoadCtrlModel("PICO 4 R");
        so.FindProperty("G3").objectReferenceValue = LoadCtrlModel("G3");
        so.FindProperty("PICO_4U_L").objectReferenceValue = LoadCtrlModel("PICO 4U L WithHand");
        so.FindProperty("PICO_4U_R").objectReferenceValue = LoadCtrlModel("PICO 4U R WithHand");
        so.ApplyModifiedPropertiesWithoutUndo();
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
                case "box":   // mj half-sizes (hx,hy,hz) → Unity scale (2hx, 2hz, 2hy)（Y=高さ）
                    go = GameObject.CreatePrimitive(PrimitiveType.Cube);
                    go.transform.localScale = new Vector3(g.size[0] * 2f, g.size[2] * 2f, g.size[1] * 2f);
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
            if (g.type == "plane")
            {
                // MuJoCo の groundplane と同じ市松模様（0.5m 格子・同系色）
                mat.color = Color.white;
                mat.mainTexture = GetCheckerTexture();
                mat.mainTextureScale = new Vector2(40f, 40f);   // 40m 床に 0.5m 格子
            }
            else if (g.rgba != null && g.rgba.Length >= 4 && g.rgba[3] < 0.99f && !solid)
            {
                // 半透明ジオム（グリッドマーカー等）: MuJoCo と同じ見え方にする
                mat.SetFloat("_Mode", 3f);   // Transparent
                mat.SetOverrideTag("RenderType", "Transparent");
                mat.SetInt("_SrcBlend", (int)UnityEngine.Rendering.BlendMode.SrcAlpha);
                mat.SetInt("_DstBlend", (int)UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha);
                mat.SetInt("_ZWrite", 0);
                mat.DisableKeyword("_ALPHATEST_ON");
                mat.EnableKeyword("_ALPHABLEND_ON");
                mat.renderQueue = 3000;
                mat.color = new Color(g.rgba[0], g.rgba[1], g.rgba[2], g.rgba[3]);
                mr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            }
            else mat.color = c;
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

    static Texture2D GetCheckerTexture()
    {
        const string texPath = "Assets/Models/floor_checker.asset";
        var existing = AssetDatabase.LoadAssetAtPath<Texture2D>(texPath);
        if (existing != null) return existing;
        var tex = new Texture2D(64, 64, TextureFormat.RGB24, true);
        Color a1 = new Color(0.25f, 0.20f, 0.15f);   // mj groundplane rgb1
        Color a2 = new Color(0.18f, 0.14f, 0.10f);   // mj groundplane rgb2
        for (int y = 0; y < 64; y++)
            for (int x = 0; x < 64; x++)
                tex.SetPixel(x, y, ((x / 32) + (y / 32)) % 2 == 0 ? a1 : a2);
        tex.Apply();
        tex.wrapMode = TextureWrapMode.Repeat;
        tex.filterMode = FilterMode.Bilinear;
        AssetDatabase.CreateAsset(tex, texPath);
        return tex;
    }

    // ヘッドセットなしでシーンを検証するプレビュー（batch: StoreClientSetup.BatchPreviews）
    [MenuItem("Tools/Store VR/4. Render Previews")]
    public static void BatchPreviews()
    {
        EditorSceneManager.OpenScene(SCENE_PATH);
        var modelsRoot = GameObject.Find("ModelsRoot");
        Transform g1 = modelsRoot != null ? modelsRoot.transform.Find("G1") : null;
        if (g1 != null) g1.gameObject.SetActive(true);   // bind ポーズのまま表示

        var camGO = new GameObject("PreviewCam");
        var cam = camGO.AddComponent<Camera>();
        cam.fieldOfView = 70f; cam.nearClipPlane = 0.05f;
        var rt = new RenderTexture(1280, 720, 24);
        cam.targetTexture = rt;

        (string, Vector3, Vector3)[] shots = {
            ("user_view",  new Vector3(0f, 1.35f, 0.4f),  new Vector3(0f, 1.0f, 4f)),
            ("overview",   new Vector3(4.5f, 4.5f, -3f),  new Vector3(0f, 0.6f, 4f)),
            ("shelf_view", new Vector3(0.2f, 1.3f, 3.0f), new Vector3(1.9f, 0.9f, 3.3f)),
            ("register",   new Vector3(1.0f, 1.4f, 5.2f), new Vector3(0.6f, 0.8f, 7.8f)),
            ("side",       new Vector3(6.5f, 2.2f, 1.2f), new Vector3(0f, 0.8f, 3.5f)),
        };
        Directory.CreateDirectory("Previews");
        foreach (var (name, pos, look) in shots)
        {
            cam.transform.position = pos;
            cam.transform.LookAt(look);
            cam.Render();
            RenderTexture.active = rt;
            var tex = new Texture2D(rt.width, rt.height, TextureFormat.RGB24, false);
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0);
            tex.Apply();
            File.WriteAllBytes("Previews/" + name + ".png", tex.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(tex);
        }
        RenderTexture.active = null;
        Debug.Log("[StoreClientSetup] previews written to Previews/");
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
