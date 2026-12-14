"""OpenAI Realtime API 音声クライアント。

構成は参照プロジェクト mobile-robot-dialogue-system の
g1_realtime_dialogue.py に倣い、pyaudio/ZMQ を sounddevice +
キネマティック RobotController に置き換えたもの。

音声: マイク 48kHz → 24kHz PCM16 に間引いて Realtime API へ送信。
返答は 24kHz PCM16 で届き、48kHz にアップサンプリングして再生する。

GA 版 API（モデル "gpt-realtime"）と旧 preview 系モデル
（"gpt-4o-realtime-preview"）の両方に対応する。セッション設定と
イベント名が微妙に異なるため、両方の表記を処理している。

システムプロンプトはシーンごとに異なるため、コンストラクタで受け取る
（dialogue/prompts.py の build_system_prompt で組み立てる）。
"""
import asyncio
import base64
import json
import os
import time

import numpy as np

from lang import tr, language
from robot_sim.presets import MOTIONS

SAMPLE_RATE = 24000
DEVICE_RATE = 48000
BLOCK = 2400  # 50 ms at 48 kHz


def build_tools(locations):
    return [
        {
            "type": "function",
            "name": "select_motion",
            "description": tr(
                "プリセット動作を再生する。話し始める前に毎回呼び出し、雰囲気に合う動作を選ぶ。",
                "Make the robot's body perform a preset gesture. Call this function at the "
                "start of every reply, before you speak, with the gesture that fits the mood. "
                "The gesture happens only through this call; it is never spoken."),
            "parameters": {
                "type": "object",
                "properties": {
                    "motion_name": {
                        "type": "string",
                        "enum": list(MOTIONS.keys()),
                        "description": tr("動作名（名前がそのまま意味になっている）",
                                          "Gesture name (the name itself says what it means)"),
                    }
                },
                "required": ["motion_name"],
            },
        },
        {
            "type": "function",
            "name": "move_to",
            "description": tr(
                "店内のプリセット位置まで移動する（グリッドに沿って自動ナビゲーション）。",
                "Walk to a preset location in the shop (automatic navigation along the grid)."),
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "enum": list(locations.keys()),
                        "description": tr("目的地の名前", "Name of the destination"),
                    }
                },
                "required": ["location"],
            },
        },
        {
            "type": "function",
            "name": "come_to_user",
            "description": tr(
                "相手（部長）のいる場所まで歩いて行く。「ここまで来て」「こっちに来て」と言われたときに使う。",
                "Walk over to where the other person (the manager) is standing. "
                "Use this when you are told \"come here\" or \"come over here\"."),
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "walk_command",
            "description": tr(
                "相対移動：前進・後退 N 歩、またはその場で左・右旋回 N 回。stop は停止。",
                "Relative movement: N steps forward or backward, or N turns to the left "
                "or right on the spot. stop halts the robot."),
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {
                        "type": "string",
                        "enum": ["forward", "backward", "turn_left", "turn_right", "stop"],
                    },
                    "steps": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 10,
                        "description": tr("歩数・回数。省略時は 1。",
                                          "Number of steps or turns. Defaults to 1."),
                    },
                },
                "required": ["direction"],
            },
        },
        {
            "type": "function",
            "name": "get_status",
            "description": tr(
                "ロボットの現在位置・向き・実行中の動作を取得する。",
                "Get the robot's current position, heading and the action in progress."),
            "parameters": {"type": "object", "properties": {}},
        },
    ]


class RealtimeDialogue:
    def __init__(self, controller, system_prompt, model=None, voice=None,
                 api_key=None, mic_device=None, out_device=None,
                 allow_barge_in=False, audio_bridge=None, status_cb=None):
        self.controller = controller
        self.system_prompt = system_prompt
        # 音声入出力の差し替え口（省略時は sounddevice でローカルの
        # マイク／スピーカーを使う）。VR プラグインはここに AudioBridge を渡す。
        #   必要なメソッド: mic_q(Queue) / play(bytes) / speaking() / clear()
        self.audio_bridge = audio_bridge
        # 接続状態の通知先（任意）。VR プラグインが統計行に表示する
        self.status_cb = status_cb or (lambda text: None)
        # settings.txt では MODEL= / VOICE= の短い名前で設定できる
        self.model = (model or os.environ.get("MODEL")
                      or os.environ.get("OPENAI_REALTIME_MODEL", "gpt-realtime"))
        self.voice = (voice or os.environ.get("VOICE")
                      or os.environ.get("OPENAI_REALTIME_VOICE", "marin"))
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.mic_device = mic_device
        self.out_device = out_device
        self._ws = None
        self._audio_out = bytearray()
        self._prefix_pending = False
        # ツアーを 1 箇所ずつ進めるためのゲート:
        # ユーザーが話すと True になり、move_to を 1 回実行すると False に戻る
        self._user_spoke = True
        # エコー対策: ロボット発話中はマイク送信を止める（--barge-in で無効化）
        self.allow_barge_in = allow_barge_in
        self._last_play_ts = 0.0
        self._out_lock = None  # created inside the event loop
        self.is_ga = not ("preview" in self.model)

    # ── session ──
    async def connect(self):
        import websockets

        url = f"wss://api.openai.com/v1/realtime?model={self.model}"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if not self.is_ga:
            headers["OpenAI-Beta"] = "realtime=v1"
        print(tr(f"[realtime] {self.model} に接続中...",
                 f"[realtime] connecting to {self.model}..."))
        self._ws = await websockets.connect(url, additional_headers=headers,
                                            max_size=10 * 1024 * 1024)
        print(tr("[realtime] 接続しました", "[realtime] connected"))

        tools = build_tools(self.controller.locations)
        # 音声認識（文字起こし）の言語も対話の言語に合わせる
        transcription = {"model": "whisper-1", "language": language()}
        if self.is_ga:
            session = {
                "type": "realtime",
                "instructions": self.system_prompt,
                "output_modalities": ["audio"],
                "audio": {
                    "input": {
                        "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                        "transcription": transcription,
                        "turn_detection": {
                            "type": "server_vad",
                            "threshold": 0.6,
                            "prefix_padding_ms": 300,
                            "silence_duration_ms": 700,
                        },
                    },
                    "output": {
                        "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                        "voice": self.voice,
                    },
                },
                "tools": tools,
                "tool_choice": "auto",
            }
        else:
            session = {
                "modalities": ["text", "audio"],
                "instructions": self.system_prompt,
                "voice": self.voice,
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "input_audio_transcription": transcription,
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": 0.6,
                    "prefix_padding_ms": 300,
                    "silence_duration_ms": 700,
                },
                "tools": tools,
                "tool_choice": "auto",
            }
        await self._send({"type": "session.update", "session": session})

    async def _send(self, msg):
        if self._ws:
            await self._ws.send(json.dumps(msg))

    # ── audio ──
    def _robot_speaking(self):
        """ロボットの音声が再生中（+ 残響の 0.4 秒）かどうか。"""
        if self.audio_bridge is not None:
            return self.audio_bridge.speaking()
        return (len(self._audio_out) > 0
                or time.monotonic() - self._last_play_ts < 0.4)

    async def stream_mic(self):
        if self.audio_bridge is not None:
            # 差し替え口あり（VR）: ヘッドセットのマイク PCM を受け取る
            import queue as _queue
            print(tr("[audio] 外部マイク入力を使用します",
                     "[audio] using the external microphone input"))
            while True:
                try:
                    chunk = self.audio_bridge.mic_q.get_nowait()
                except _queue.Empty:
                    await asyncio.sleep(0.01)
                    continue
                if not self.allow_barge_in and self._robot_speaking():
                    continue
                await self._send({
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(chunk).decode(),
                })

        import sounddevice as sd

        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()

        def callback(indata, frames, time_info, status):
            pcm = np.frombuffer(bytes(indata), dtype=np.int16)
            down = pcm[::2]  # 48 kHz → 24 kHz
            loop.call_soon_threadsafe(queue.put_nowait, down.tobytes())

        with sd.RawInputStream(samplerate=DEVICE_RATE, channels=1, dtype="int16",
                               blocksize=BLOCK, device=self.mic_device,
                               callback=callback):
            print(tr("[audio] マイク開始 (48kHz→24kHz)",
                     "[audio] microphone started (48kHz→24kHz)"))
            while True:
                chunk = await queue.get()
                # ロボット発話中のマイク入力は送らない（スピーカーの回り込みで
                # VAD が誤発火し、発話が途中で切れるのを防ぐ）
                if not self.allow_barge_in and self._robot_speaking():
                    continue
                await self._send({
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(chunk).decode(),
                })

    async def play_audio(self):
        if self.audio_bridge is not None:
            # 差し替え口あり（VR）: ローカルスピーカーは使わない
            print(tr("[audio] ロボット音声は外部出力へ送信します",
                     "[audio] robot voice goes to the external output"))
            while True:
                await asyncio.sleep(1.0)

        import sounddevice as sd

        loop = asyncio.get_running_loop()

        def callback(outdata, frames, time_info, status):
            need = frames  # frames at 48 kHz → need//2 samples of 24 kHz audio
            take = min(len(self._audio_out) // 2 * 2, need)  # bytes, int16-aligned
            chunk = bytes(self._audio_out[:take])
            del self._audio_out[:take]
            if take:
                self._last_play_ts = time.monotonic()
            pcm = np.frombuffer(chunk, dtype=np.int16)
            up = np.repeat(pcm, 2)  # 24 kHz → 48 kHz
            out = np.zeros(frames, dtype=np.int16)
            out[:min(len(up), frames)] = up[:frames]
            outdata[:] = out.tobytes()

        stream = sd.RawOutputStream(samplerate=DEVICE_RATE, channels=1, dtype="int16",
                                    blocksize=BLOCK, device=self.out_device,
                                    callback=callback)
        with stream:
            print(tr("[audio] スピーカー開始", "[audio] speaker started"))
            while True:
                await asyncio.sleep(0.1)

    # ── tool dispatch ──
    def _run_tool(self, name, args):
        c = self.controller
        if name == "select_motion":
            return c.command_motion(args.get("motion_name", ""))
        if name in MOTIONS:
            # モデルが動作名をそのまま関数名にして呼ぶことがある（nod {} / wave {} など）。
            # エラーで突き返すと言い直しで 1 往復ぶん発話が遅れるので、そのまま再生する。
            return c.command_motion(name)
        if name == "move_to":
            if not self._user_spoke:
                return {"ok": False,
                        "error": tr(
                            "お客様の返事を待ってから次の移動をしてください。"
                            "まず質問がないか聞いて、発話を終えてください。",
                            "Wait for the other person to reply before moving again. "
                            "First ask whether they have any questions, then finish speaking.")}
            result = c.command_move_to(args.get("location", ""))
            if result.get("ok"):
                self._user_spoke = False
            return result
        if name == "come_to_user":
            result = c.command_come_to_user()
            if result.get("ok") and not result.get("already_near"):
                self._user_spoke = False
            return result
        if name == "walk_command":
            return c.command_walk(args.get("direction", "stop"),
                                  args.get("steps", 1) or 1)
        if name == "get_status":
            st = c.status()
            where = st.get("nearest_location", "?")
            if "user_direction" in st:
                user_near = st.get("user_nearest_location", "?")
                print(tr(f"[robot] 状態確認 → 自分は {where} 付近 / 部長は {user_near} 付近 "
                         f"({st['user_direction']} {st['user_distance_m']}m)",
                         f"[robot] status → robot near {where} / manager near {user_near} "
                         f"({st['user_direction']}, {st['user_distance_m']} m)"))
            else:
                print(tr(f"[robot] 状態確認 → {where} 付近", f"[robot] status → near {where}"))
            return st
        return {"ok": False, "error": f"unknown tool {name}"}

    async def _wait_for_arrival(self, eta_sec):
        """移動が完了する（アクションキューが空になる）まで待つ。

        移動系ツールはこれにより「到着してから」結果を返す。GPT は結果が
        届くまで次の発話を生成しないので、ツアーのテンポが歩行と同期する。
        （asyncio.sleep なので音声ストリームはブロックしない）"""
        timeout = max(10.0, float(eta_sec) * 2 + 10)
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            await asyncio.sleep(0.2)
            if self.controller.status()["current_action"] == "idle":
                break

    async def _handle_function_call(self, ev):
        name = ev.get("name", "")
        call_id = ev.get("call_id", "")
        try:
            args = json.loads(ev.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        result = self._run_tool(name, args)

        # move_to は 2 段階で応答する:
        #   ① 即座に「移動開始」を返し、「こちらへどうぞ」の一言を促す
        #   ② 到着したらシステムメッセージで合図し、紹介を話させる
        # （プロンプト任せだと無言で歩き出すことがあるため、機構で保証する）
        if name in ("move_to", "come_to_user") and result.get("ok") \
                and not result.get("already_near"):
            eta = result.get("eta_sec", 10)
            start_result = {
                "ok": True, "status": "moving", "eta_sec": eta,
                "note": tr(
                    "移動を開始しました。今すぐ『では、こちらへどうぞ。"
                    "ついてきてください』のように一言だけ声をかけてください。"
                    "到着したら合図しますので、それまで場所の紹介はしないでください。",
                    "Movement has started. Right now, say just one short line such as "
                    "\"This way, please. Follow me.\" You will get a signal when you "
                    "arrive; do not describe the place until then."),
            }
            await self._send({
                "type": "conversation.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": json.dumps(start_result, ensure_ascii=False),
                },
            })
            await self._send({"type": "response.create"})
            await self._wait_for_arrival(eta)
            arrived = self.controller.status()
            await self._send({
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "system",
                    "content": [{
                        "type": "input_text",
                        "text": (tr(f"（{args.get('location', '')} に到着しました。"
                                    "この場所を 1〜2 文で紹介してください。）",
                                    f"(You have arrived at {args.get('location', '')}. "
                                    "Introduce this place in one or two sentences.)")
                                 if name == "move_to" else
                                 tr("（部長のそばに到着しました。1〜2 文で声をかけてください。）",
                                    "(You have arrived next to the manager. "
                                    "Say one or two sentences to them.)")),
                    }],
                },
            })
            await self._send({"type": "response.create"})
            return

        # walk_command（stop 以外）は完了までブロックして 1 回で結果を返す
        moving = (name == "walk_command" and result.get("ok")
                  and args.get("direction") != "stop")
        if moving:
            await self._wait_for_arrival(result.get("eta_sec", 10))
            result = {"ok": True, "arrived": True, **self.controller.status()}
        await self._send({
            "type": "conversation.item.create",
            "item": {
                "type": "function_call_output",
                "call_id": call_id,
                "output": json.dumps(result, ensure_ascii=False),
            },
        })
        await self._send({"type": "response.create"})

    # ── event loop ──
    async def recv_loop(self):
        async for raw in self._ws:
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            t = ev.get("type", "")

            if t == "session.created":
                self.status_cb(tr("接続済み", "connected"))
                print(tr("[realtime] セッション確立", "[realtime] session established")
                      + f" model={ev.get('session', {}).get('model', '?')}")
                if self.allow_barge_in:
                    print(tr("🎤 話しかけてください（話し始めるとロボットの発話は中断されます）\n",
                             "🎤 Go ahead and speak (speaking interrupts the robot)\n"))
                else:
                    print(tr("🎤 話しかけてください（ロボットの発話が終わってから話してください）\n",
                             "🎤 Go ahead and speak (wait until the robot has finished talking)\n"))

            elif t in ("response.output_audio.delta", "response.audio.delta"):
                b64 = ev.get("delta", "")
                if b64:
                    pcm = base64.b64decode(b64)
                    if self.audio_bridge is not None:
                        self.audio_bridge.play(pcm)
                    else:
                        self._audio_out.extend(pcm)

            elif t in ("response.output_audio_transcript.delta",
                       "response.audio_transcript.delta"):
                if self._prefix_pending:
                    print(tr("🤖 ジーワン: ", "🤖 G1: "), end="", flush=True)
                    self._prefix_pending = False
                print(ev.get("delta", ""), end="", flush=True)

            elif t in ("response.output_audio_transcript.done",
                       "response.audio_transcript.done"):
                print()

            elif t == "response.function_call_arguments.done":
                asyncio.create_task(self._handle_function_call(ev))

            elif t == "input_audio_buffer.speech_started":
                self._user_spoke = True
                # barge-in: drop queued robot speech, stop the current gesture
                self._audio_out.clear()
                if self.audio_bridge is not None:
                    self.audio_bridge.clear()
                self.controller.stop_gesture()
                print(tr("\n🎤 [聞き取り中...]", "\n🎤 [listening...]"))

            elif t == "conversation.item.input_audio_transcription.completed":
                heard = (ev.get("transcript") or "").strip()
                if heard:
                    print(tr("👤 ユーザー: ", "👤 You: ") + heard)

            elif t == "response.created":
                # プレフィックスは最初の発話テキストが届いた時にだけ表示する
                # （function call だけの response で連続表示されるのを防ぐ）
                self._prefix_pending = True

            elif t == "error":
                print(tr("\n[realtime エラー] ", "\n[realtime error] ") + f"{ev.get('error', ev)}")

    async def run(self):
        if not self.api_key:
            raise RuntimeError(tr(
                "OPENAI_API_KEY が設定されていません（export OPENAI_API_KEY=sk-... を実行してください）",
                "OPENAI_API_KEY is not set (write it in settings.txt, or run: export OPENAI_API_KEY=sk-...)"))
        await self.connect()
        await asyncio.gather(self.stream_mic(), self.recv_loop(), self.play_audio())
