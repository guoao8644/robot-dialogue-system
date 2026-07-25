using System;

// JsonUtility-friendly protocol classes (no external JSON package needed).

// ---- server -> client : world state ----
[Serializable] public class BodyT { public string n; public float[] p; public float[] q; }   // name, pos[3], quat[w,x,y,z]
[Serializable] public class ClientInfo {
    public int id; public string device; public string role; public string slot; public int character;
    public float gaitph; public float gaitamp;   // server-authoritative walk gait (phase, 0..1 amplitude)
    public int lgest; public int rgest;           // hand gesture: 0=relax, 1=point (trigger), 2=fist (grip)
}
[Serializable] public class WorldState { public float t; public BodyT[] bodies; public ClientInfo[] clients; public string you;
    public int n;      // サーバー側の連番（欠番 = パケットロス）
    public int ack;    // サーバーが最後に受け取った VrInput.seq（往復遅延の計測用）
}

// ---- server -> client : spatial voice frame (binary on the wire; this is the decoded form) ----
public class AudioFrame { public string src; public int seq; public short[] pcm; }   // src="robot"/slot; seq for dedup; pcm=int16@22050

// ---- client -> server : VR input ----
[Serializable] public class HeadPose { public float[] pos = new float[3]; public float yaw; public float pitch; }
[Serializable] public class HandPose { public float[] pos = new float[3]; public float[] rot = new float[4]; public int ok; public int gest; }   // rot = mj-frame quat [w,x,y,z]; ok=1 when tracked; gest 0=relax/1=point/2=fist
[Serializable] public class VrInput {
    public int seq;                          // 遅延計測用の連番
    public string device;
    public string name;
    public int present = 1;                  // 1 while the headset is worn; 0 when doffed -> server hides the avatar
    public int ready;                       // 1 once the client has aligned its camera to the avatar (server may calibrate + drive)
    public int character = 1;               // which lobby character (1..7) this user picked; broadcast so others clone it
    public HeadPose head = new HeadPose();
    public HandPose left = new HandPose();
    public HandPose right = new HandPose();
}
