using System;
using System.Text;
using UnityEngine;
using UnityEngine.Android;

// Captures the headset microphone and streams it to the server as 0xA1 voice frames (the same
// wire format the robot narration uses), tagged with THIS user's slot id so the server fans it
// out to the other clients and they play it 3D at this avatar's head.
//
//   [0xA1][srcLen u8][srcId utf8][seq u16 LE][nSamp u16 LE][int16 PCM LE @22050]
//
// Open-mic with a simple amplitude gate (voice-activity): silence isn't sent, so two headsets in
// the same physical room don't pump constant hiss at each other. 512-sample frames keep every
// packet < MTU (no fragmentation), matching VoiceStreamer/audio_stream.py.
public class MicStreamer
{
    public const int SR = 22050;              // must match VoiceStreamer.SR / audio_stream.SR
    const int FRAME = 512;                    // samples per packet (512*2+header < MTU)
    const int MAGIC = 0xA1;
    const float GATE = 0.012f;                // RMS below this = treated as silence (not sent)
    const int HANGOVER = 12;                  // keep sending this many frames after speech dips (avoids clipping word-tails)

    string device;                            // mic device name ("" = default)
    AudioClip clip;
    int clipSamples;
    int readPos;                              // last sample index we pulled
    int seq;
    int hang;
    bool running;
    readonly float[] frame = new float[FRAME];
    byte[] pkt;                               // reused send buffer
    string srcId = "";                        // our slot ("male1"); set once known

    public bool Running => running;

    public void RequestPermission()
    {
#if UNITY_ANDROID
        if (!Permission.HasUserAuthorizedPermission(Permission.Microphone))
            Permission.RequestUserPermission(Permission.Microphone);
#endif
    }

    public void Start()
    {
        if (running) return;
#if UNITY_ANDROID
        if (!Permission.HasUserAuthorizedPermission(Permission.Microphone))
        { Permission.RequestUserPermission(Permission.Microphone); return; }   // try again next frame
#endif
        if (Microphone.devices == null || Microphone.devices.Length == 0)
        { Debug.LogWarning("[MicStreamer] no microphone device"); return; }
        device = Microphone.devices[0];
        clip = Microphone.Start(device, true, 1, SR);      // 1s ring, looping
        if (clip == null) { Debug.LogWarning("[MicStreamer] Microphone.Start failed"); return; }
        clipSamples = clip.samples;
        readPos = 0; seq = 0; hang = 0; running = true;
        Debug.Log("[MicStreamer] capturing '" + device + "' @" + SR + "Hz");
    }

    public void Stop()
    {
        if (!running) return;
        try { Microphone.End(device); } catch (Exception) { }
        running = false;
    }

    // Called each frame from VrClient. `src` = our slot id (from WorldState.you); sender = the socket.
    public void Pump(string src, StateClient client)
    {
        if (!running || clip == null || client == null || string.IsNullOrEmpty(src)) return;
        srcId = src;
        int mic = Microphone.GetPosition(device);           // newest captured sample index (wraps at clipSamples)
        if (mic < 0) return;
        // number of fresh samples since we last read (handles ring wrap)
        int avail = mic - readPos; if (avail < 0) avail += clipSamples;
        while (avail >= FRAME)
        {
            clip.GetData(frame, readPos);                   // GetData reads FRAME samples starting at readPos (wraps)
            readPos = (readPos + FRAME) % clipSamples;
            avail -= FRAME;
            SendFrame();
        }
    }

    void SendFrame()
    {
        // voice-activity gate with hangover so we don't cut off word tails
        double sum = 0; for (int i = 0; i < FRAME; i++) sum += frame[i] * frame[i];
        float rms = Mathf.Sqrt((float)(sum / FRAME));
        if (rms >= GATE) hang = HANGOVER; else if (hang > 0) hang--; else { seq = (seq + 1) & 0xFFFF; return; }

        byte[] sb = Encoding.UTF8.GetBytes(srcId);
        int need = 2 + sb.Length + 4 + FRAME * 2;
        if (pkt == null || pkt.Length < need) pkt = new byte[need];
        int o = 0;
        pkt[o++] = (byte)MAGIC; pkt[o++] = (byte)sb.Length;
        Array.Copy(sb, 0, pkt, o, sb.Length); o += sb.Length;
        pkt[o++] = (byte)(seq & 0xFF); pkt[o++] = (byte)((seq >> 8) & 0xFF);
        pkt[o++] = (byte)(FRAME & 0xFF); pkt[o++] = (byte)((FRAME >> 8) & 0xFF);
        for (int i = 0; i < FRAME; i++)
        {
            short s = (short)Mathf.Clamp(frame[i] * 32767f, -32768f, 32767f);
            pkt[o++] = (byte)(s & 0xFF); pkt[o++] = (byte)((s >> 8) & 0xFF);
        }
        seq = (seq + 1) & 0xFFFF;
        // The srcId is our own slot; the server relays to OTHERS (never echoes to us), so no self-hear.
        // We must NOT play our own voice locally either — VoiceStreamer only plays received srcIds.
        // client is the transport; expose a raw send.
        Sender?.Invoke(pkt, need);
    }

    // VrClient wires this to StateClient.SendRaw so MicStreamer stays transport-agnostic.
    public Action<byte[], int> Sender;
}
