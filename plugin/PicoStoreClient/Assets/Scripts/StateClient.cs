using System;
using System.Collections.Generic;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Threading;
using System.Text;
using UnityEngine;

// UDP client: sends VR input to the server, receives world-state stream on a background
// thread (keeps only the newest packet). Non-blocking for the Unity main thread.
//
// Discovery is defensive, because home routers love to eat broadcast packets:
//  - while discovering, every input packet is sent to 255.255.255.255, the /24 directed
//    broadcast (e.g. 192.168.10.255) AND an optional fallback unicast IP
//  - the server is locked ONLY when a packet parses as a real WorldState from a real
//    unicast source (a stray junk datagram once locked us onto "0.0.0.0" forever)
//  - if the state stream goes silent for 3 s, we drop back to discovery (self-heals
//    across server restarts / IP changes)
public class StateClient
{
    UdpClient udp;
    IPEndPoint server;
    int serverPort;
    Thread rxThread;
    volatile bool running;
    volatile bool discovering;
    readonly object lk = new object();
    WorldState latest;
    long lastRxTicks;
    readonly List<IPEndPoint> probes = new List<IPEndPoint>();
    // spatial-audio stream: binary frames (magic 0xA1) share this socket; queued for the main thread
    readonly Queue<AudioFrame> audioQ = new Queue<AudioFrame>();
    readonly object audioLk = new object();
    const int AUDIO_Q_MAX = 256;

    public StateClient(string serverIp, int serverPort, int localPort, string fallbackIp = null)
    {
        this.serverPort = serverPort;
        discovering = string.IsNullOrEmpty(serverIp) || serverIp.ToLower() == "auto";
        server = new IPEndPoint(discovering ? IPAddress.Broadcast : IPAddress.Parse(serverIp), serverPort);

        probes.Add(new IPEndPoint(IPAddress.Broadcast, serverPort));
        foreach (IPAddress ip in LocalIPv4s())                       // /24 directed broadcast per interface
        {
            byte[] b = ip.GetAddressBytes(); b[3] = 255;
            probes.Add(new IPEndPoint(new IPAddress(b), serverPort));
        }
        if (!string.IsNullOrEmpty(fallbackIp) && IPAddress.TryParse(fallbackIp, out IPAddress fb))
            probes.Add(new IPEndPoint(fb, serverPort));

        try { udp = new UdpClient(localPort); }
        catch (SocketException)                                      // port held by a stale app instance -> any free port works,
        {                                                            // the server replies to whatever source port it sees
            udp = new UdpClient(0);
            Debug.LogWarning("[StateClient] port " + localPort + " busy, using an ephemeral port");
        }
        udp.EnableBroadcast = true;
        lastRxTicks = DateTime.UtcNow.Ticks;
        running = true;
        rxThread = new Thread(RxLoop) { IsBackground = true };
        rxThread.Start();
        Debug.Log("[StateClient] discovery probes: " + string.Join(", ", probes));
    }

    public int RxCount { get { return rxCount; } }          // 受信した WorldState 総数
    volatile int rxCount;

    public bool Connected { get { return !discovering; } }
    public string ServerAddress { get { return server != null ? server.Address.ToString() : "?"; } }

    static List<IPAddress> LocalIPv4s()
    {
        var list = new List<IPAddress>();
        try
        {
            foreach (NetworkInterface ni in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (ni.OperationalStatus != OperationalStatus.Up ||
                    ni.NetworkInterfaceType == NetworkInterfaceType.Loopback) continue;
                foreach (UnicastIPAddressInformation ua in ni.GetIPProperties().UnicastAddresses)
                    if (ua.Address.AddressFamily == AddressFamily.InterNetwork) list.Add(ua.Address);
            }
        }
        catch (Exception e) { Debug.LogWarning("[StateClient] iface enum failed: " + e.Message); }
        return list;
    }

    void RxLoop()
    {
        IPEndPoint any = new IPEndPoint(IPAddress.Any, 0);
        while (running)
        {
            try
            {
                byte[] data = udp.Receive(ref any);
                if (data.Length >= 6 && data[0] == 0xA1) { ParseAudio(data); continue; }   // binary voice frame
                WorldState ws;
                try { ws = JsonUtility.FromJson<WorldState>(Encoding.UTF8.GetString(data)); }
                catch (Exception) { continue; }                       // junk datagram
                if (ws == null || ws.bodies == null || ws.bodies.Length == 0) continue;
                if (discovering)
                {
                    if (IPAddress.Any.Equals(any.Address) || IPAddress.Broadcast.Equals(any.Address)) continue;
                    server = new IPEndPoint(any.Address, serverPort);
                    discovering = false;
                    Debug.Log("[StateClient] discovered server at " + any.Address);
                }
                lock (lk) { latest = ws; }
                rxCount++;
                Interlocked.Exchange(ref lastRxTicks, DateTime.UtcNow.Ticks);
            }
            catch (Exception)
            {
                if (!running) break;                                  // socket closed on Stop()
            }
        }
    }

    public WorldState GetLatest()
    {
        lock (lk) { return latest; }
    }

    // [0xA1][srcLen][srcId][seq u16][nSamp u16][int16 PCM LE].  Decoded on the rx thread, drained on main.
    void ParseAudio(byte[] d)
    {
        int L = d[1]; int off = 2 + L;
        if (L <= 0 || d.Length < off + 4) return;
        string src = Encoding.UTF8.GetString(d, 2, L);
        int seq = d[off] | (d[off + 1] << 8);
        int n = d[off + 2] | (d[off + 3] << 8); off += 4;
        if (n <= 0 || d.Length < off + n * 2) return;
        short[] pcm = new short[n];
        Buffer.BlockCopy(d, off, pcm, 0, n * 2);                       // ARM is little-endian: matches the wire
        lock (audioLk)
        {
            audioQ.Enqueue(new AudioFrame { src = src, seq = seq, pcm = pcm });
            while (audioQ.Count > AUDIO_Q_MAX) audioQ.Dequeue();       // stall guard: drop oldest
        }
    }

    public bool TryGetAudio(out string src, out int seq, out short[] pcm)
    {
        lock (audioLk)
        {
            if (audioQ.Count > 0) { AudioFrame f = audioQ.Dequeue(); src = f.src; seq = f.seq; pcm = f.pcm; return true; }
        }
        src = null; seq = 0; pcm = null; return false;
    }

    public void SendInput(string json)
    {
        // watchdog: locked server went silent -> back to discovery
        if (!discovering && (DateTime.UtcNow - new DateTime(Interlocked.Read(ref lastRxTicks), DateTimeKind.Utc)).TotalSeconds > 3.0)
        {
            discovering = true;
            lock (lk) { latest = null; }
            Debug.LogWarning("[StateClient] state stream silent for 3s -> re-discovering");
        }
        byte[] b = Encoding.UTF8.GetBytes(json);
        try
        {
            if (discovering) foreach (IPEndPoint p in probes) udp.Send(b, b.Length, p);
            else udp.Send(b, b.Length, server);
        }
        catch (Exception) { }
    }

    // Send a raw datagram (e.g. a 0xA1 voice frame) to the locked server. No-op while still
    // discovering — we don't spray audio to broadcast addresses.
    public void SendRaw(byte[] b, int len)
    {
        if (discovering || b == null || len <= 0) return;
        try { udp.Send(b, len, server); } catch (Exception) { }
    }

    public void Stop()
    {
        running = false;
        try { udp.Close(); } catch (Exception) { }
    }
}
