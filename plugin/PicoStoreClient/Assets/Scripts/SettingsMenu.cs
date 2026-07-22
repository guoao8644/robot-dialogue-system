using System.Collections.Generic;
using UnityEngine;
using UnityEngine.XR;

// In-VR settings panel, opened by the LEFT menu button. A worldspace 3D panel (no Canvas/UI
// package needed — matches the lobby's collider+laser+trigger pattern) that lets the user pick a
// LOCOMOTION MODE: 0 = smooth (default), 1 = teleport + snap-turn. The choice persists in
// PlayerPrefs "locomotionMode" and VrClient.Locomote() branches on SettingsMenu.Mode.
public class SettingsMenu : MonoBehaviour
{
    Camera cam;
    Transform camOffset;
    public int Mode { get; private set; }
    public bool IsOpen { get; private set; }

    GameObject panel;
    LineRenderer ray;
    readonly List<GameObject> options = new List<GameObject>();
    readonly List<TextMesh> labels = new List<TextMesh>();
    bool prevMenu, prevTrigger;
    int hovered = -1;

    static readonly string[] OPTION_TEXT = { "移动: 平滑\nSmooth move", "移动: 瞬移+转向\nTeleport + Snap" };

    public void Init(Camera camera, Transform offset)
    {
        cam = camera; camOffset = offset;
        Mode = Mathf.Clamp(PlayerPrefs.GetInt("locomotionMode", 0), 0, 1);
    }

    // Called every frame by VrClient.
    public void Tick()
    {
        // toggle with the LEFT menu button (rising edge)
        InputDevice left = InputDevices.GetDeviceAtXRNode(XRNode.LeftHand);
        bool menu = false;
        if (left.isValid && !left.TryGetFeatureValue(CommonUsages.menuButton, out menu))
            left.TryGetFeatureValue(CommonUsages.secondaryButton, out menu);   // fallback: Y button
        if (menu && !prevMenu) Toggle();
        prevMenu = menu;

        if (!IsOpen) return;
        AimAndSelect();
    }

    void Toggle()
    {
        IsOpen = !IsOpen;
        if (panel == null && IsOpen) Build();
        if (panel != null)
        {
            panel.SetActive(IsOpen);
            if (IsOpen) PlaceInFront();
        }
    }

    void PlaceInFront()
    {
        if (cam == null) return;
        Vector3 fwd = Vector3.ProjectOnPlane(cam.transform.forward, Vector3.up).normalized;
        if (fwd.sqrMagnitude < 1e-4f) fwd = Vector3.forward;
        panel.transform.position = cam.transform.position + fwd * 1.5f + Vector3.up * -0.1f;
        panel.transform.rotation = Quaternion.LookRotation(fwd, Vector3.up);
        Refresh();
    }

    void Build()
    {
        panel = new GameObject("SettingsPanel");
        // backboard
        var bg = GameObject.CreatePrimitive(PrimitiveType.Quad);
        bg.name = "bg"; bg.transform.SetParent(panel.transform, false);
        bg.transform.localScale = new Vector3(1.1f, 0.9f, 1f);
        bg.transform.localPosition = new Vector3(0f, 0f, 0.02f);
        Object.Destroy(bg.GetComponent<Collider>());
        bg.GetComponent<MeshRenderer>().sharedMaterial = FlatMat(new Color(0.06f, 0.09f, 0.14f, 0.92f), true);

        var title = MakeText("设置 / Settings", 0.42f);
        title.transform.SetParent(panel.transform, false);
        title.transform.localPosition = new Vector3(0f, 0.32f, 0f);

        for (int i = 0; i < OPTION_TEXT.Length; i++)
        {
            var opt = GameObject.CreatePrimitive(PrimitiveType.Quad);
            opt.name = "opt" + i; opt.transform.SetParent(panel.transform, false);
            opt.transform.localScale = new Vector3(0.95f, 0.28f, 1f);
            opt.transform.localPosition = new Vector3(0f, 0.05f - i * 0.34f, 0f);
            var bc = opt.AddComponent<BoxCollider>(); bc.size = new Vector3(1f, 1f, 0.2f);
            opt.GetComponent<MeshRenderer>().sharedMaterial = FlatMat(new Color(0.16f, 0.22f, 0.30f, 1f), false);
            options.Add(opt);

            var t = MakeText(OPTION_TEXT[i], 0.30f);
            t.transform.SetParent(opt.transform, false);
            t.transform.localPosition = new Vector3(0f, 0f, -0.02f);
            t.transform.localScale = new Vector3(1f / 0.95f * 0.01f, 1f / 0.28f * 0.01f, 1f) * 100f; // undo parent scale
            labels.Add(t);
        }

        var rayGo = new GameObject("Ray"); rayGo.transform.SetParent(panel.transform, false);
        ray = rayGo.AddComponent<LineRenderer>();
        ray.material = FlatMat(new Color(0.4f, 0.9f, 1f, 1f), false);
        ray.widthMultiplier = 0.006f; ray.positionCount = 2; ray.useWorldSpace = true;
    }

    void AimAndSelect()
    {
        // build the ray from the RIGHT controller in world space (same as the lobby)
        InputDevice dev = InputDevices.GetDeviceAtXRNode(XRNode.RightHand);
        Vector3 origin, dir;
        if (dev.isValid && dev.TryGetFeatureValue(CommonUsages.devicePosition, out Vector3 lp)
            && dev.TryGetFeatureValue(CommonUsages.deviceRotation, out Quaternion lr))
        {
            origin = camOffset != null ? camOffset.TransformPoint(lp) : lp;
            Quaternion wr = camOffset != null ? camOffset.rotation * lr : lr;
            dir = wr * Vector3.forward;
        }
        else if (cam != null) { origin = cam.transform.position; dir = cam.transform.forward; }
        else return;

        hovered = -1; Vector3 end = origin + dir * 3f;
        if (Physics.Raycast(origin, dir, out RaycastHit hit, 6f))
            for (int i = 0; i < options.Count; i++)
                if (hit.collider.gameObject == options[i]) { hovered = i; end = hit.point; }
        if (ray != null) { ray.SetPosition(0, origin); ray.SetPosition(1, end); }
        Refresh();

        // confirm with the trigger (rising edge; try digital, else analog)
        bool trig = false;
        if (dev.isValid && !dev.TryGetFeatureValue(CommonUsages.triggerButton, out trig))
            if (dev.TryGetFeatureValue(CommonUsages.trigger, out float tv)) trig = tv > 0.6f;
        if (hovered >= 0 && trig && !prevTrigger)
        {
            Mode = hovered;
            PlayerPrefs.SetInt("locomotionMode", Mode); PlayerPrefs.Save();
            IsOpen = false; panel.SetActive(false);
        }
        prevTrigger = trig;
    }

    void Refresh()
    {
        for (int i = 0; i < options.Count; i++)
        {
            Color c = i == Mode ? new Color(0.15f, 0.45f, 0.30f, 1f)
                    : i == hovered ? new Color(0.25f, 0.35f, 0.48f, 1f)
                    : new Color(0.16f, 0.22f, 0.30f, 1f);
            var mr = options[i].GetComponent<MeshRenderer>();
            if (mr != null && mr.sharedMaterial != null) mr.sharedMaterial.color = c;
        }
    }

    static TextMesh MakeText(string s, float size)
    {
        var go = new GameObject("label");
        var tm = go.AddComponent<TextMesh>();
        tm.text = s; tm.anchor = TextAnchor.MiddleCenter; tm.alignment = TextAlignment.Center;
        tm.characterSize = 0.01f * size; tm.fontSize = 90; tm.color = Color.white;
        return tm;
    }

    static Material FlatMat(Color c, bool transparent)
    {
        var m = new Material(Shader.Find("Unlit/Color"));
        if (m.shader == null || transparent) m = new Material(Shader.Find("Standard"));
        m.color = c;
        if (transparent)
        {
            m.SetFloat("_Mode", 3);
            m.SetInt("_SrcBlend", (int)UnityEngine.Rendering.BlendMode.SrcAlpha);
            m.SetInt("_DstBlend", (int)UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha);
            m.SetInt("_ZWrite", 0); m.EnableKeyword("_ALPHABLEND_ON"); m.renderQueue = 3000;
        }
        return m;
    }
}
