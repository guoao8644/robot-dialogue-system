using UnityEngine;

// MuJoCo world (right-handed, Z-up) <-> Unity (left-handed, Y-up).
// The server sends body world transforms in MuJoCo frame: pos [x,y,z], quat [w,x,y,z].
public static class CoordConvert
{
    // MuJoCo (x right, y forward, z up)  ->  Unity (x right, y up, z forward)
    public static Vector3 Pos(float x, float y, float z)
    {
        return new Vector3(x, z, y);          // swap Y<->Z (up axis)
    }

    // Frame-conversion homomorphism for the same axis swap: preserves composition,
    // so Quat(a*b) == Quat(a)*Quat(b) and world-frame rotation deltas convert exactly.
    public static Quaternion Quat(float w, float x, float y, float z)
    {
        return new Quaternion(-x, -z, -y, w);
    }

    // Unity pos -> the VR-frame pos the server expects (right-handed, Y-up).
    public static float[] UnityToVr(Vector3 p)
    {
        return new float[] { p.x, p.y, -p.z };
    }

    // Unity world rotation -> MuJoCo-frame quat [w,x,y,z] (inverse of Quat above).
    public static float[] UnityToMjQuat(Quaternion q)
    {
        return new float[] { q.w, -q.x, -q.z, -q.y };
    }
}
