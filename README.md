**English** | [日本語](README.ja.md)

# G1 Robot Voice Dialogue System

Talk by voice with a Unitree G1 robot simulated in MuJoCo, driven by GPT-Realtime.
Speak into the microphone and GPT controls the robot's **gestures** (39 presets) and
**movement** (5 places in the shop).

```
Your voice → GPT-Realtime → the robot answers and moves (MuJoCo simulation)
```

**Requirements**

- **Python 3.10 or later** (3.12 recommended and tested; check with `python --version`)
- macOS / Windows
- A microphone and headphones
- An OpenAI API key that can use the Realtime API

---

## 1. Install (3 steps)

Open a terminal in the project folder and run:

```bash
python -m venv .venv
.venv\Scripts\activate             # macOS: source .venv/bin/activate
pip install -r requirements.txt

copy settings.example.txt settings.txt    # macOS: cp settings.example.txt settings.txt
```

Open `settings.txt` and write your own OpenAI API key:

```
OPENAI_API_KEY=sk-xxxxxxxx
ROBOT_LANG=en
VOICE=marin
```

> `settings.txt` is git-ignored, so it is safe to keep your key there.

## 2. Run

```bash
python main.py         # Windows (macOS: mjpython main.py)
```

> Run it in the terminal where the virtual environment from step 1 is activated.

When the window opens and you see `🎤 Go ahead and speak`, just talk into the microphone.

**You play the manager** (that is how `prompt_en.txt` sets the scene). Tell "G1", the robot
clerk on the shop floor, to change the product layout. The robot first takes your idea on
board, then comes back with concerns and alternatives based on what it has seen on the floor.

- "Hello" → it waves hello
- "**I'm thinking of piling up detergent on the display table by the entrance**" → the main
  topic: it acknowledges → asks questions → raises a concern and offers an alternative
- "**Take me to the shelf**" → it actually walks there
- "**Come over here**" → it walks to where you (the manager) are standing
- "Take three steps forward", "Stop" and so on also work

It is easiest to see if you move the manager with the arrow keys first and then say
"Come over here".

**Headphones recommended.** Wait until the robot has finished talking before you speak.

| Window controls | |
|------|------|
| `Z` | Switch the view (starts in the customer's view; free view → robot's view → …) |
| `↑↓←→` | Move and turn the customer (the human model) |
| Mouse | Drag to rotate, wheel to zoom |

**Try it without an API key** (typed commands):

```bash
python main.py --text       # macOS: mjpython main.py --text
# commands: m wave / go register / w 3 / stop / q
```

### Language: English or Japanese

The robot speaks **English by default**. For Japanese, write `ROBOT_LANG=ja` in
`settings.txt`, or start with `--lang ja` (the option wins over `settings.txt`).

| | `ROBOT_LANG=en` (default) | `ROBOT_LANG=ja` |
|------|------|------|
| Prompt file | `prompt_en.txt` | `prompt.txt` |
| Tool definitions, gesture and place descriptions sent to GPT | English | Japanese |
| Speech recognition | English | Japanese |
| Messages in the terminal | English | Japanese |

## 3. Customize

| What you want to change | File to edit |
|------|------|
| The robot's role, the shop setting, the tour, the conversation rules | **`prompt_en.txt`** (Japanese: `prompt.txt`) |
| Which gestures it uses (choose from 39) | `robot_sim/presets.py` |
| Where it can walk to | `scenes/store/config.py` |
| The shop itself (shelves, products, …) | `scenes/store/scene.xml` |

The prompt is an ordinary text file. Edit it, save it and restart: that is all.
`{motions}` and `{locations}` are replaced automatically with the two lists.

```
robot-dialogue-system/
├── prompt_en.txt   ★ the robot's personality and rules, English (edit this first)
├── prompt.txt        the same in Japanese
├── main.py           entry point
├── lang.py           English / Japanese switch
├── motions/          motion data for the 39 gestures
├── scenes/           scenes (store) + the G1 robot model (g1)
├── robot_sim/        motion playback, walking, path planning
├── dialogue/         GPT-Realtime client
├── plugin/           PICO VR bridge (loaded only with --vr)
└── RobotStoreVR.apk  app for PICO (see section 4)
```

To make a new scene: copy `scenes/store/` and edit it, rewrite the prompt file to match,
and write `SCENE=<scene name>` in `settings.txt`. In `config.py`, `desc_en` is the English
description of a place and `desc` the Japanese one (`desc` is used if `desc_en` is missing).

## 4. (Optional) Try it in PICO VR

Put the headset on, **stand in the shop as the customer**, and talk with the robot.
Your voice is picked up by the headset microphone and the robot's voice comes from the headset.
The controllers in your hands also show up, in position, on the PC screen.

What you need: a **PICO 4 / PICO 4 Ultra** on the same Wi-Fi as the PC.

### 4-1. Install the APK (first time only)

1. Turn on **developer mode** on the headset:
   Settings → device information → tap "Software version" 7 times →
   Developer options → turn on "USB debugging"
2. Connect the headset to the PC with a USB cable. In the headset, choose **Allow** when it
   asks "Allow USB debugging?"
3. On the PC, run the following (`adb` is part of Android Platform Tools;
   on macOS: `brew install android-platform-tools`)

   ```bash
   adb devices                       # the device serial is listed when the connection is OK
   adb install -r RobotStoreVR.apk
   ```

### 4-2. Start

**On the PC** (just add `--vr`; without it everything works as before):

```bash
python main.py --vr                # macOS: mjpython main.py --vr
```

**On the headset**: Library → use the filter at the top left to choose
"**Unknown sources**" → start **RobotStoreVR**.

> Sideloaded apps do not appear in the normal list. Many people get stuck here.

**You do not need to enter an IP address.** If the headset is on the same Wi-Fi as the PC it
finds the server by itself (the client looks for the server with a UDP broadcast).
If the PC firewall asks on the first start, choose "Allow".

In VR mode the human figure disappears from the PC screen and the controllers are shown at
the positions of your hands instead.

If you want to cut in while the robot is talking, add `--barge-in`
(a headset leaks little sound, so this is the more comfortable way in VR):

```bash
python main.py --vr --barge-in     # macOS: mjpython main.py --vr --barge-in
```

### 4-3. Play the robot's voice on the PC as well

In VR the robot's voice normally comes only from the headset. If **the people around you
should hear it too**, in a class or a demo, write this in `settings.txt`
(the headset keeps playing the sound as well):

```
VR_SPEAKER=1
VR_SPEAKER_DEVICE=Jabra      # leave it out to use the OS default output
```

You can give the device as a number or as part of its name, but **the name is recommended**:
the numbers shift whenever a device is plugged in or removed. `python main.py --list-audio`
prints the list.

If you leave the device out, the sound goes to the OS default output (which may be a monitor
or TV connected over HDMI). The output actually used is printed at startup, so check it
(messages from the VR plugin are in Japanese):

```
[vr] ロボットの声を PC でも再生します: Jabra SPEAK 510 USB
```

For outputs that do not accept 24 kHz, such as HDMI, the audio is converted automatically to
that device's default rate (you will see `（48000Hz に変換して出力）`).
If the name you gave is not found, the available outputs are listed.

> If the headset microphone picks up the PC speakers, the robot may stop at the sound of its
> own voice when `--barge-in` is on. Turn the volume down if that happens.

### 4-4. When VR does not work

- **The headset cannot find the server** → check that the PC and the PICO are on the same
  network (the broadcast does not get through if the PC is wired and the PICO is on Wi-Fi,
  on a guest network, or with AP isolation). If it still fails, tell the headset the PC's IP
  address directly (no rebuild needed):

  ```bash
  adb shell "echo 192.168.1.10 > /sdcard/Android/data/com.demo.robotstorevr/files/server_ip.txt"
  ```

- **Your voice does not arrive** → the app pauses, and the microphone with it, while the
  headset is not on your head. To see the communication in numbers, start with `VR_STATS=5`:
  the receive rate, microphone and latency are printed every 5 seconds.
- **The app is not in the library** → filter by "Unknown sources" (see 4-2)

The technical details (network protocol, rebuilding the Unity project) are in
[plugin/README.md](plugin/README.md) (in Japanese).

## 5. Troubleshooting

- **No window opens on macOS** → start it with `mjpython main.py`
- **The robot stops in the middle of a sentence** → the microphone is picking up the speakers. Use headphones
- **The robot says gesture names aloud, such as "(select_motion: wave)", instead of moving** →
  that happens with older models. Write `MODEL=gpt-realtime-2.1-mini` in `settings.txt`
- **Cannot connect to the API** → check the network, and the Realtime API access and balance of your OpenAI account
- **The microphone does not react** → find its number with `python main.py --list-audio` and pass it with
  `--mic-device <number>`. On macOS, also check the microphone permission
- **The robot answers in the wrong language** → check `ROBOT_LANG` in `settings.txt`
  (the language in use is printed on the first line at startup)

---

Step-by-step course handbooks (in Japanese): [macOS](HANDBOOK_mac.md) / [Windows](HANDBOOK_windows.md).

Credits: the scene and motion data come from `mobile-robot-dialogue-system` (MIT),
the G1 model from [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) (BSD-3-Clause),
and the voice dialogue uses the [OpenAI Realtime API](https://platform.openai.com/docs/guides/realtime).
