using System.Collections.Generic;
using UnityEngine;
using UnityEngine.XR;

// 店舗シーン用のリーンな VR クライアント（PicoAquariumClient の VrClient を簡素化）。
//  - HMD + コントローラーを読み、ユーザー位姿（mj 座標の x,y,yaw）をサーバーへ送る
//  - サーバーから届く g1_* ボディ位姿（rest からの世界回転デルタ）をロボットの
//    glb ノードに適用する（関節計算なし・Transform を置くだけ）
//  - ロボット音声は VoiceStreamer がロボット頭部で空間再生、マイクは MicStreamer が
//    0xA1 フレームでサーバーへストリーミング
//  - 左スティック = 移動、右スティック = 旋回（SettingsMenu でテレポート切替）
public class StoreVrClient : MonoBehaviour
{
    [Header("Server")]
    public string serverIp = "auto";           // "auto" = UDP ブロードキャストで自動発見
    public string fallbackServerIp = "";       // ルーターがブロードキャストを落とす場合の保険
    public int serverPort = 9101;
    public int localPort = 9102;
    public string device = "pico";

    [Header("Scene")]
    public Transform modelsRoot;               // "G1" ルートを含む
    public Camera hmdCamera;

    [Header("Spawn (MuJoCo coords)")]
    public Vector2 spawnXY = new Vector2(1.8f, 0f);   // user model の初期位置
    public float spawnYawDeg = 180f;                  // mj yaw（180° = -x 方向 = ロボットの方）

    [Header("View")]
    public float eyeHeight = 1.35f;   // 視点の高さ（G1=1.29m より少し高いくらいに正規化）
    public bool showHands = true;     // 自分の手（コントローラー）を VR 内に表示する

    [Header("Locomotion")]
    public float moveSpeed = 1.5f;
    public float turnSpeed = 60f;
    public float snapAngle = 30f;
    public float teleportStep = 1.5f;

    [Header("Smoothing / collision")]
    public float smoothing = 22f;
    public float bodyRadius = 0.22f;
    public bool solidWalls = true;

    const int SOLID_LAYER = 8;

    class Tgt { public Vector3 pos; public Quaternion rot; public bool init; }

    StateClient client;
    VoiceStreamer voice;
    MicStreamer mic;
    SettingsMenu settings;
    readonly Dictionary<string, Transform> bones = new Dictionary<string, Transform>();
    readonly Dictionary<string, Quaternion> bindRot = new Dictionary<string, Quaternion>();
    readonly Dictionary<Transform, Tgt> targets = new Dictionary<Transform, Tgt>();
    Transform camOffset, xrOrigin;
    Transform handL, handR;           // VR 内に表示する自分の手
    Transform g1Root, g1Body;
    SphereCollider headProbe;
    bool g1Seen;
    string you = "";
    bool wasPresent = true;
    bool leftStickEngaged, rightStickEngaged;
    float lastBuzz = -1f;

    // ── 計測（5 秒ごとに logcat へ）: 物体更新レート・損失・往復遅延・描画fps ──
    int inputSeq;
    readonly Dictionary<int, float> sendAt = new Dictionary<int, float>();
    int lastRxCount, lastStateN, gotStates, winFirstN;
    float statsNext, rttSum, rttMax;
    int rttCount, framesSinceStats;

    void Start()
    {
        if (hmdCamera == null) hmdCamera = Camera.main;
        if (hmdCamera != null)
        {
            camOffset = hmdCamera.transform.parent;
            xrOrigin = camOffset != null ? (camOffset.parent != null ? camOffset.parent : camOffset) : null;
        }

        // スポーン位置: mj (x,y) → Unity (x, 0, y)。yaw 180°(mj -x) → Unity -x を向く
        if (xrOrigin != null)
        {
            xrOrigin.position = new Vector3(spawnXY.x, 0f, spawnXY.y);
            float mjYaw = spawnYawDeg * Mathf.Deg2Rad;
            // mj 方位 (cos,sin,0) → Unity (cos, 0, sin)。Unity の yaw = atan2(x, z)
            Vector3 fwd = new Vector3(Mathf.Cos(mjYaw), 0f, Mathf.Sin(mjYaw));
            xrOrigin.rotation = Quaternion.LookRotation(fwd, Vector3.up);
        }

        if (modelsRoot != null)
        {
            g1Root = modelsRoot.Find("G1");
            if (g1Root != null) g1Root.gameObject.SetActive(false);   // 最初のパケットまで非表示
            foreach (Transform t in modelsRoot.GetComponentsInChildren<Transform>(true))
                if (!bones.ContainsKey(t.name)) { bones[t.name] = t; bindRot[t.name] = t.rotation; }
        }

        // 視覚専用ノード（mj では geom）は親リンクに固定して一緒に動かす
        string[,] rigid = { {"g1_head_link","g1_torso_link"}, {"g1_logo_link","g1_torso_link"},
                            {"g1_pelvis_contour_link","g1_pelvis"},
                            {"g1_left_rubber_hand","g1_left_wrist_yaw_link"},
                            {"g1_right_rubber_hand","g1_right_wrist_yaw_link"} };
        for (int i = 0; i < rigid.GetLength(0); i++)
            if (bones.TryGetValue(rigid[i, 0], out Transform part) && bones.TryGetValue(rigid[i, 1], out Transform link))
                part.SetParent(link, true);

        // 壁・棚から頭を押し戻すプローブ + ロボットのボディカプセル
        if (solidWalls && hmdCamera != null)
        {
            var probe = new GameObject("HeadProbe");
            probe.transform.SetParent(hmdCamera.transform, false);
            headProbe = probe.AddComponent<SphereCollider>();
            headProbe.isTrigger = true; headProbe.radius = bodyRadius;

            var gb = new GameObject("G1Body") { layer = SOLID_LAYER };
            var cc = gb.AddComponent<CapsuleCollider>();
            cc.radius = 0.32f; cc.height = 1.5f; cc.direction = 1;
            g1Body = gb.transform; gb.SetActive(false);
        }

        // サーバー IP の上書き（再ビルド不要）: persistentDataPath/server_ip.txt に
        // IP を書くと unicast フォールバック先になる（別サブネットでも到達可能なら繋がる）。
        //   adb shell "echo <PCのIP> > /sdcard/Android/data/com.demo.robotstorevr/files/server_ip.txt"
        try
        {
            string cfg = System.IO.Path.Combine(Application.persistentDataPath, "server_ip.txt");
            if (System.IO.File.Exists(cfg))
            {
                string ip = System.IO.File.ReadAllText(cfg).Trim();
                if (ip.Length > 0) { fallbackServerIp = ip; Debug.Log("[StoreVrClient] server_ip.txt -> " + ip); }
            }
        }
        catch (System.Exception e) { Debug.LogWarning("[StoreVrClient] server_ip.txt read failed: " + e.Message); }

        try { client = new StateClient(serverIp, serverPort, localPort, fallbackServerIp); }
        catch (System.Exception e) { Debug.LogError("[StoreVrClient] StateClient failed: " + e.Message); }

        voice = new VoiceStreamer(null);
        if (hmdCamera != null && FindFirstObjectByType<AudioListener>() == null)
            hmdCamera.gameObject.AddComponent<AudioListener>();

        mic = new MicStreamer();
        mic.Sender = (b, len) => { if (client != null) client.SendRaw(b, len); };
        mic.RequestPermission();

        settings = new GameObject("SettingsMenu").AddComponent<SettingsMenu>();
        settings.Init(hmdCamera, camOffset);

        if (showHands && camOffset != null)
        {
            // シーンに配置済みの公式コントローラーモデル（PXR_ControllerLoader）
            handL = camOffset.Find("HandL");
            handR = camOffset.Find("HandR");
            if (handL == null || handR == null)
                Debug.LogWarning("[StoreVrClient] HandL/HandR が見つかりません（シーン再生成が必要）");
        }

        Debug.Log($"[StoreVrClient] {device} -> {serverIp}:{serverPort}, indexed {bones.Count} nodes, " +
                  $"g1_pelvis? {bones.ContainsKey("g1_pelvis")}");
    }

    void Update()
    {
        if (client == null) return;

        InputDevice hmd = InputDevices.GetDeviceAtXRNode(XRNode.Head);
        bool present = !hmd.isValid ||
                       !hmd.TryGetFeatureValue(CommonUsages.userPresence, out bool p) || p;
        wasPresent = present;

        try
        {
            ApplyWorldState();
            DrainAudio();
            Interpolate();
            if (g1Body != null && g1Seen && bones.TryGetValue("g1_pelvis", out Transform pel))
                g1Body.position = pel.position + Vector3.up * 0.0f;
        }
        catch (System.Exception e)
        {
            if (Time.frameCount % 300 == 0) Debug.LogException(e);
        }

        if (settings != null) settings.Tick();
        UpdateHands();
        NormalizeEyeHeight();
        Locomote();
        CollisionPushback();
        SendInput();

        framesSinceStats++;
        if (Time.realtimeSinceStartup >= statsNext)
        {
            float span = 5f;
            if (statsNext > 0f)
            {
                // 真のロス = サーバーが送った数(連番の増分) - 実際に届いた数。
                // 「届いたが次のフレームまでに新しいのが来て上書きされた」分は
                // ロスではない（常に最新状態を描画するので実害なし）
                int rx = client.RxCount - lastRxCount;
                int sentByServer = (winFirstN != 0 && lastStateN > winFirstN) ? lastStateN - winFirstN + 1 : rx;
                float lossPct = sentByServer > 0 ? 100f * Mathf.Max(0, sentByServer - rx) / sentByServer : 0f;
                string rtt = rttCount > 0 ? $"{rttSum / rttCount:F0}ms(max {rttMax:F0})" : "n/a";
                Debug.Log($"[diag] 物体更新 {rx / span:F1}Hz 受信 / {gotStates / span:F1}Hz 描画反映 | " +
                          $"実ロス {lossPct:F1}% | 往復遅延 {rtt} | 描画 {framesSinceStats / span:F1}fps");
                // 高さの診断: 追跡された生の値と、床からの見かけの高さ
                InputDevice hd = InputDevices.GetDeviceAtXRNode(XRNode.Head);
                InputDevice lh = InputDevices.GetDeviceAtXRNode(XRNode.LeftHand);
                hd.TryGetFeatureValue(CommonUsages.devicePosition, out Vector3 hp);
                Vector3 lp = Vector3.zero;
                bool lhOk = lh.isValid && lh.TryGetFeatureValue(CommonUsages.devicePosition, out lp);
                Debug.Log($"[diag2] 生の高さ 頭{hp.y:F2}m 左手{lp.y:F2}m(追跡{lhOk}) | " +
                          $"床からの高さ 頭{(hmdCamera != null ? hmdCamera.transform.position.y : 0f):F2}m " +
                          $"左手{(handL != null ? handL.position.y : 0f):F2}m | " +
                          $"XR原点補正 {(xrOrigin != null ? xrOrigin.position.y : 0f):+0.00;-0.00}m");
            }
            lastRxCount = client.RxCount;
            gotStates = rttCount = 0; winFirstN = 0; rttSum = rttMax = 0f; framesSinceStats = 0;
            statsNext = Time.realtimeSinceStartup + span;
        }
    }

    void ApplyWorldState()
    {
        WorldState ws = client.GetLatest();
        if (ws == null || ws.bodies == null) return;
        if (!string.IsNullOrEmpty(ws.you)) you = ws.you;

        if (ws.n != 0 && ws.n != lastStateN)          // 新しい状態を描画に反映した
        {
            if (winFirstN == 0) winFirstN = ws.n;
            lastStateN = ws.n;
            gotStates++;
            if (ws.ack != 0 && sendAt.TryGetValue(ws.ack, out float t0))
            {
                float rtt = (Time.realtimeSinceStartup - t0) * 1000f;
                rttSum += rtt; rttCount++;
                if (rtt > rttMax) rttMax = rtt;
                sendAt.Remove(ws.ack);
            }
        }
        foreach (BodyT b in ws.bodies)
        {
            if (b == null || b.p == null || b.q == null || string.IsNullOrEmpty(b.n)) continue;
            if (!bones.TryGetValue(b.n, out Transform tr)) continue;
            if (!g1Seen && b.n.StartsWith("g1_") && g1Root != null)
            {
                g1Root.gameObject.SetActive(true); g1Seen = true;
                if (g1Body != null) g1Body.gameObject.SetActive(true);
            }
            Vector3 pos = CoordConvert.Pos(b.p[0], b.p[1], b.p[2]);
            // サーバーは rest からの世界回転デルタを送る → bind に積む
            Quaternion rot = CoordConvert.Quat(b.q[0], b.q[1], b.q[2], b.q[3]) * bindRot[b.n];
            SetTarget(tr, pos, rot);
        }
    }

    void SetTarget(Transform tr, Vector3 pos, Quaternion rot)
    {
        if (!targets.TryGetValue(tr, out Tgt t)) { t = new Tgt(); targets[tr] = t; }
        if (!t.init) { tr.position = pos; tr.rotation = rot; t.init = true; }
        t.pos = pos; t.rot = rot;
    }

    void Interpolate()
    {
        float a = 1f - Mathf.Exp(-smoothing * Time.deltaTime);
        foreach (var kv in targets)
        {
            Transform tr = kv.Key; Tgt t = kv.Value;
            if (tr == null) continue;
            if ((tr.position - t.pos).sqrMagnitude > 0.25f) { tr.position = t.pos; tr.rotation = t.rot; }
            else { tr.position = Vector3.Lerp(tr.position, t.pos, a); tr.rotation = Quaternion.Slerp(tr.rotation, t.rot, a); }
        }
    }

    void DrainAudio()
    {
        if (voice == null || client == null) return;
        while (client.TryGetAudio(out string src, out int seq, out short[] pcm)) voice.Feed(src, seq, pcm);
        if (voice.Has("robot"))
        {
            Vector3 pnt;
            if (bones.TryGetValue("g1_head_link", out Transform h)) pnt = h.position;
            else if (bones.TryGetValue("g1_pelvis", out Transform pv)) pnt = pv.position + Vector3.up * 0.5f;
            else pnt = Vector3.zero;
            if (pnt != Vector3.zero) voice.SetPosition("robot", pnt);
        }
        if (mic != null)
        {
            if (!mic.Running) mic.Start();
            // ヘッドセットを外している間はマイクを送らない（外したまま
            // 環境音を送り続けると音声認識が幻聴する）
            if (wasPresent)
                mic.Pump(string.IsNullOrEmpty(you) ? "user" : you, client);
        }
    }

    // コントローラーの姿勢を毎フレーム反映（ネットワークを介さないローカル描画）
    void UpdateHands()
    {
        UpdateHand(XRNode.LeftHand, handL);
        UpdateHand(XRNode.RightHand, handR);
    }

    void UpdateHand(XRNode node, Transform tr)
    {
        if (tr == null) return;
        InputDevice dev = InputDevices.GetDeviceAtXRNode(node);
        if (!dev.isValid ||
            !dev.TryGetFeatureValue(CommonUsages.devicePosition, out Vector3 pos) ||
            !dev.TryGetFeatureValue(CommonUsages.deviceRotation, out Quaternion rot))
            return;                       // 未トラッキング: モデルは Loader 側が非表示にする
        // デバイス姿勢は XR セッション空間 = Camera Offset のローカル空間そのもの
        tr.localPosition = pos;
        tr.localRotation = rot;
    }

    // 視点の高さを eyeHeight (1.35m = G1 より少し上) に完全固定する。
    // 実際の頭の上下位置は無視（座っていても立っていても同じ高さ）。
    // 回転と水平方向の頭の動きはそのままトラッキングされる
    void NormalizeEyeHeight()
    {
        if (xrOrigin == null || hmdCamera == null) return;
        Vector3 pos = xrOrigin.position;
        pos.y += eyeHeight - hmdCamera.transform.position.y;
        xrOrigin.position = pos;
    }

    void Locomote()
    {
        if (xrOrigin == null || hmdCamera == null) return;
        if (settings != null && settings.IsOpen) return;
        int mode = settings != null ? settings.Mode : 0;
        if (mode == 1) { LocomoteTeleport(); return; }

        InputDevice lc = InputDevices.GetDeviceAtXRNode(XRNode.LeftHand);
        if (lc.isValid && lc.TryGetFeatureValue(CommonUsages.primary2DAxis, out Vector2 ax) &&
            ax.sqrMagnitude > 0.04f)
        {
            Vector3 fwd = Vector3.ProjectOnPlane(hmdCamera.transform.forward, Vector3.up).normalized;
            Vector3 right = Vector3.Cross(Vector3.up, fwd);
            xrOrigin.position += (fwd * ax.y + right * ax.x) * (moveSpeed * Time.deltaTime);
        }
        InputDevice rc = InputDevices.GetDeviceAtXRNode(XRNode.RightHand);
        if (rc.isValid && rc.TryGetFeatureValue(CommonUsages.primary2DAxis, out Vector2 rx) &&
            Mathf.Abs(rx.x) > 0.25f)
            xrOrigin.RotateAround(hmdCamera.transform.position, Vector3.up, rx.x * turnSpeed * Time.deltaTime);
    }

    void LocomoteTeleport()
    {
        InputDevice lc = InputDevices.GetDeviceAtXRNode(XRNode.LeftHand);
        Vector2 ax = Vector2.zero;
        bool haveL = lc.isValid && lc.TryGetFeatureValue(CommonUsages.primary2DAxis, out ax);
        if (haveL && ax.magnitude > 0.7f)
        {
            if (!leftStickEngaged)
            {
                leftStickEngaged = true;
                Vector3 fwd = Vector3.ProjectOnPlane(hmdCamera.transform.forward, Vector3.up).normalized;
                Vector3 right = Vector3.Cross(Vector3.up, fwd);
                Vector3 dir = (fwd * ax.y + right * ax.x); dir.y = 0f;
                if (dir.sqrMagnitude > 1e-4f) { xrOrigin.position += dir.normalized * teleportStep; Buzz(XRNode.LeftHand); }
            }
        }
        else if (!haveL || ax.magnitude < 0.3f) leftStickEngaged = false;

        InputDevice rc = InputDevices.GetDeviceAtXRNode(XRNode.RightHand);
        Vector2 rx = Vector2.zero;
        bool haveR = rc.isValid && rc.TryGetFeatureValue(CommonUsages.primary2DAxis, out rx);
        if (haveR && Mathf.Abs(rx.x) > 0.7f)
        {
            if (!rightStickEngaged)
            {
                rightStickEngaged = true;
                xrOrigin.RotateAround(hmdCamera.transform.position, Vector3.up, Mathf.Sign(rx.x) * snapAngle);
                Buzz(XRNode.RightHand);
            }
        }
        else if (!haveR || Mathf.Abs(rx.x) < 0.3f) rightStickEngaged = false;
    }

    static readonly Collider[] hits = new Collider[16];
    static readonly float[] bodyHeights = { 0f, -0.55f, -1.05f, -1.45f };
    void CollisionPushback()
    {
        if (!solidWalls || headProbe == null || xrOrigin == null) return;
        Vector3 head = hmdCamera.transform.position;
        Vector3 bestPush = Vector3.zero; float bestDist = 0f;
        foreach (float dy in bodyHeights)
        {
            Vector3 p = head + Vector3.up * dy;
            if (p.y < 0.15f) continue;
            int n = Physics.OverlapSphereNonAlloc(p, bodyRadius, hits, 1 << SOLID_LAYER, QueryTriggerInteraction.Ignore);
            for (int i = 0; i < n; i++)
            {
                Collider c = hits[i];
                if (c == null || c == headProbe) continue;
                if (Physics.ComputePenetration(headProbe, p, Quaternion.identity,
                                               c, c.transform.position, c.transform.rotation,
                                               out Vector3 dir, out float dist) && dist > bestDist)
                {
                    Vector3 push = dir * dist; push.y = 0f;
                    bestPush = push; bestDist = dist;
                }
            }
        }
        if (bestDist > 0f)
        {
            xrOrigin.position += bestPush;
            if (Time.time - lastBuzz > 0.15f) { lastBuzz = Time.time; Buzz(XRNode.LeftHand); Buzz(XRNode.RightHand); }
        }
    }

    void Buzz(XRNode node)
    {
        InputDevice d = InputDevices.GetDeviceAtXRNode(node);
        if (d.isValid && d.TryGetHapticCapabilities(out HapticCapabilities caps) && caps.supportsImpulse)
            d.SendHapticImpulse(0, 0.5f, 0.08f);
    }

    // ユーザー位姿を mj 座標で直接送る: pos = (u.x, u.z, u.y), yaw = atan2(f.z, f.x)
    void SendInput()
    {
        inputSeq++;
        sendAt[inputSeq] = Time.realtimeSinceStartup;
        if (sendAt.Count > 240) { foreach (var k in new List<int>(sendAt.Keys)) { if (k < inputSeq - 120) sendAt.Remove(k); } }
        VrInput inp = new VrInput { seq = inputSeq, device = device, name = device + "-user",
                                    present = wasPresent ? 1 : 0, ready = 1 };
        if (hmdCamera != null)
        {
            Transform cam = hmdCamera.transform;
            inp.head.pos = new float[] { cam.position.x, cam.position.z, cam.position.y };
            Vector3 fh = Vector3.ProjectOnPlane(cam.forward, Vector3.up);
            if (fh.sqrMagnitude > 1e-6f)
                inp.head.yaw = Mathf.Atan2(fh.z, fh.x);
        }
        FillHand(XRNode.LeftHand, inp.left);
        FillHand(XRNode.RightHand, inp.right);
        client.SendInput(JsonUtility.ToJson(inp));
    }

    // コントローラーのワールド位置を mj 座標で送る（デスクトップ側の手マーカー用）
    void FillHand(XRNode node, HandPose hp)
    {
        InputDevice dev = InputDevices.GetDeviceAtXRNode(node);
        if (dev.isValid && dev.TryGetFeatureValue(CommonUsages.devicePosition, out Vector3 p))
        {
            Vector3 w = camOffset != null ? camOffset.TransformPoint(p) : p;
            hp.pos = new float[] { w.x, w.z, w.y };
            // 姿勢も送る（デスクトップ側でコントローラー形状を正しい向きで描くため）
            if (dev.TryGetFeatureValue(CommonUsages.deviceRotation, out Quaternion r))
            {
                Quaternion wr = camOffset != null ? camOffset.rotation * r : r;
                hp.rot = CoordConvert.UnityToMjQuat(wr);
            }
            hp.ok = 1;
        }
        else hp.ok = 0;
    }

    void OnDestroy()
    {
        if (mic != null) mic.Stop();
        if (client != null) client.Stop();
    }
}
