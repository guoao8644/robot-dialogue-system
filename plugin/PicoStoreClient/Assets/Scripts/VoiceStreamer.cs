using System.Collections.Generic;
using UnityEngine;

// Spatial streaming voice playback. One stream per source id ("robot", or later a user slot).
// The network thread feeds int16 PCM into a per-source ring buffer; a streaming AudioClip's
// PCMReaderCallback drains it on the audio thread. The AudioSource is 3D and positioned at the
// source each frame -> Unity applies the distance attenuation. Built to also carry P2P mic voice.
public class VoiceStreamer
{
    public const int SR = 22050;                 // must match the server (audio_stream.SR)
    const int PREBUF = SR / 5;                    // 200 ms jitter buffer: wait for this much before (re)playing
    const int REPRIME_AFTER = SR / 4;             // only a SUSTAINED gap (>250ms, i.e. end of utterance / big stall)
                                                 // re-primes; a single lost packet is just a ~23ms gap, not a dropout

    class Stream
    {
        public GameObject go;
        public AudioSource src;
        public float[] ring;
        public int rpos, wpos, count;
        public bool primed;                      // false until PREBUF buffered
        public int emptyRun;                     // consecutive silent samples (underrun length)
        public int lastSeq = -1;                 // last accepted seq (for dedup of the resent/duplicate frames)
        public int staleRun;                     // consecutive "stale seq" rejects (a long run = server seq reset)
        public int nRecv, nDup, nGap, nReprime;  // diag counters
        public float nextLog;
        public readonly object lk = new object();
    }

    readonly Dictionary<string, Stream> streams = new Dictionary<string, Stream>();
    readonly Transform parent;

    public VoiceStreamer(Transform parent) { this.parent = parent; }

    Stream GetOrCreate(string id)
    {
        if (streams.TryGetValue(id, out Stream s)) return s;
        s = new Stream { ring = new float[SR * 3] };            // 3 s ring
        s.go = new GameObject("voice_" + id);
        if (parent != null) s.go.transform.SetParent(parent, false);
        s.src = s.go.AddComponent<AudioSource>();
        s.src.spatialBlend = 1f;                                // fully 3D -> distance attenuation
        s.src.dopplerLevel = 0f;
        s.src.rolloffMode = AudioRolloffMode.Linear;
        s.src.minDistance = 1.5f;                               // full volume within 1.5 m of the robot
        s.src.maxDistance = 16f;                                // inaudible past 16 m
        s.src.loop = true;
        Stream cap = s;
        AudioClip clip = AudioClip.Create("voice_" + id, SR, 1, SR, true, data => OnRead(cap, data));
        s.src.clip = clip; s.src.Play();
        streams[id] = s;
        return s;
    }

    static void OnRead(Stream s, float[] data)                 // audio thread: drain the ring through a jitter buffer
    {
        lock (s.lk)
        {
            if (!s.primed)                                     // hold silent until PREBUF buffered
            {
                if (s.count < PREBUF) { System.Array.Clear(data, 0, data.Length); return; }
                s.primed = true; s.emptyRun = 0;
            }
            for (int i = 0; i < data.Length; i++)
            {
                if (s.count > 0) { data[i] = s.ring[s.rpos]; s.rpos = (s.rpos + 1) % s.ring.Length; s.count--; s.emptyRun = 0; }
                else { data[i] = 0f; s.emptyRun++; }           // brief gap: keep going (don't turn 1 lost packet into 200ms)
            }
            if (s.emptyRun > REPRIME_AFTER && s.primed) { s.primed = false; s.nReprime++; }  // sustained silence -> re-prime
        }
    }

    public void Feed(string id, int seq, short[] pcm)          // main thread: enqueue received PCM (seq-deduped)
    {
        Stream s = GetOrCreate(id);
        lock (s.lk)
        {
            s.nRecv++;
            if (s.lastSeq >= 0)                                 // dedup the temporal-FEC resends & reorders
            {
                int diff = (seq - s.lastSeq) & 0xFFFF;          // 0=dup, 1..N=newer, >32000=old(wrap-safe)
                if (diff == 0 || diff > 32000)
                {
                    // A single stale seq is a resend/reorder. A sustained run means the server's
                    // counter was RESET (server restart) -> resync, or every later narration would
                    // be discarded as "old" and the guide goes silent forever.
                    if (++s.staleRun < 8) { s.nDup++; goto stats; }
                    s.nReprime++;                               // resync accepted below
                }
                else if (diff > 1) s.nGap++;                    // a frame went missing (both copies lost)
            }
            s.staleRun = 0;
            s.lastSeq = seq;
            for (int i = 0; i < pcm.Length; i++)
            {
                s.ring[s.wpos] = pcm[i] * (1f / 32768f);
                s.wpos = (s.wpos + 1) % s.ring.Length;
                if (s.count < s.ring.Length) s.count++;
                else s.rpos = (s.rpos + 1) % s.ring.Length;    // overflow -> drop oldest
            }
            stats:
            if (Time.unscaledTime > s.nextLog && s.nRecv > 0)
            {
                s.nextLog = Time.unscaledTime + 5f;
                Debug.Log($"[Voice:{id}] recv={s.nRecv} dup={s.nDup} gaps(lost)={s.nGap} reprimes={s.nReprime}");
                s.nRecv = s.nDup = s.nGap = s.nReprime = 0;
            }
        }
    }

    public bool Has(string id) { return streams.ContainsKey(id); }

    public void SetPosition(string id, Vector3 pos)
    {
        if (streams.TryGetValue(id, out Stream s) && s.go != null) s.go.transform.position = pos;
    }
}
