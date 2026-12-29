<div align="center">

# CropClap

**A screenshot app you control with your hands. Clap, and the picture is saved.**

<a href="https://youtu.be/PAzdKYvgZ7Y"><img src="images/demo.gif" alt="Hand signs select an area, draw a frame and an arrow, type a word, and a clap saves the screenshot" width="860"></a>

**[Watch the full video on YouTube, with the sound of the clap](https://youtu.be/PAzdKYvgZ7Y)**

</div>

## The idea

I wanted to bring computer vision and a microcontroller together in one project that does something useful. In CropClap a
webcam reads your hand signs, so you can crop, draw and write on your screen without touching anything. When you are done,
you clap. A sound sensor on an Arduino hears it and the screenshot is saved.

## Which gesture does what

| | On camera | Sign | What it does |
|:---:|:---:|---|---|
| <img src="images/hand-thumb.svg" alt="" width="64"> | <img src="images/sign-thumb.jpg" alt="Thumbs up in front of the camera" width="190"> | **Thumbs up** | Start a screenshot |
| <img src="images/hand-open.svg" alt="" width="64"> | <img src="images/sign-open.jpg" alt="Open hand" width="190"> | **Open hand** | Move the cursor |
| <img src="images/hand-pinch.svg" alt="" width="64"> | <img src="images/sign-pinch.jpg" alt="Thumb and index finger pinch" width="190"> | **Pinch and pull** | Select the area, draw shapes and arrows, move text |
| <img src="images/hand-select.svg" alt="" width="64"> | <img src="images/sign-select.jpg" alt="Index and middle finger apart" width="190"> | **Index + middle, apart** | Press the tool, colour or key under the cursor |
| <img src="images/hand-index.svg" alt="" width="64"> | <img src="images/sign-index.jpg" alt="Index finger up" width="190"> | **Index finger** | Draw and write freely |
| <img src="images/hand-erase.svg" alt="" width="64"> | <img src="images/sign-erase.jpg" alt="Index and middle finger together" width="190"> | **Index + middle, together** | Erase |
| <img src="images/hand-ok.svg" alt="" width="64"> | <img src="images/sign-ok.jpg" alt="Thumb and index finger form a ring" width="190"> | **OK sign, held still** | Undo |
| <img src="images/hand-three.svg" alt="" width="64"> | <img src="images/sign-three.jpg" alt="Three fingers up" width="190"> | **Three fingers** | Go one step back |
| <img src="images/hand-clap.svg" alt="" width="64"> | <img src="images/sign-clap.jpg" alt="A clap" width="190"> | **Clap** | Save the screenshot |
| <img src="images/hand-close.svg" alt="" width="64"> | <img src="images/sign-close.jpg" alt="Index and little finger up" width="190"> | **Index + little finger** | Close the app |

Mouse and keyboard work at any time too.

## From screen to screenshot

| 1. Select | 2. Draw | 3. Type in the air |
|:---:|:---:|:---:|
| <img src="images/step-select-area.jpg" alt="Selecting a part of the screen" width="290"> | <img src="images/step-draw.jpg" alt="A frame and an arrow drawn on the selected part" width="290"> | <img src="images/step-type.jpg" alt="The on-screen keyboard" width="290"> |
| Pinch at one corner and pull | Frames, arrows, lines, freehand | Move over a key and press it with two fingers |

Then clap. Without a selected area, a clap takes the whole screen. The picture goes to `Pictures\CropClap` and to the clipboard.

## How it works

```mermaid
flowchart LR
    subgraph PC [Windows PC, Python]
        A[Webcam<br/>OpenCV] --> B[21 points per hand<br/>MediaPipe] --> C[Hand signs<br/>geometry and smoothing] --> D[State machine<br/>what is allowed now] --> E[Editor<br/>Qt] --> F[Screenshot<br/>PNG and clipboard]
        G[Clap filter<br/>short sound or noise?] --> D
    end
    subgraph UNO [Arduino Uno, C++]
        H[Sound sensor<br/>interrupt on D2] --> I[Firmware<br/>measures each sound]
        J[Red, yellow, green<br/>status lights]
    end
    I -- USB serial --> G
    D -- USB serial --> J
```

1. **See.** OpenCV reads the webcam. MediaPipe finds 21 points on each hand.
2. **Understand.** Distances between those points tell which fingers are up. No extra training was needed.
3. **Smooth.** A One Euro filter keeps the cursor steady when the hand is slow and quick when it is fast.
4. **Hear.** The Arduino measures how long each sound lasts. A clap is short, so sounds over 0.4 seconds are ignored.
5. **Save.** The clap takes the picture. Strokes made by accident while the hands moved to clap are removed first.

## The circuit

<img src="images/circuit.png" alt="Circuit: three LEDs with 330 ohm resistors on D8, D9 and D10, sound sensor on D2, optional button on D3" width="860">

| Part | Uno pin | Job |
|---|---|---|
| HW-484 sound sensor, DO | D2 | Hears the clap |
| Red LED, 330 Ω | D8 | Ready |
| Yellow LED, 330 Ω | D9 | Blinks while selecting, stays on while drawing |
| Green LED, 330 Ω | D10 | Screenshot saved |
| Push button (optional) | D3 | Starts or cancels a screenshot |

<img src="images/hardware.jpg" alt="The real build with Uno board, sound sensor, breadboard and three lights" width="860">

## Skills demonstrated

| Area | What I did | Where |
|---|---|---|
| **Computer vision** | Real-time hand tracking, nine hand signs from geometry, protection against double detections | [`tracker.py`](cropclap/tracker.py), [`gestures.py`](cropclap/gestures.py) |
| **Signal processing** | One Euro smoothing for the cursor, telling a clap from longer noise | [`gestures.py`](cropclap/gestures.py), [`clap.py`](cropclap/clap.py) |
| **Embedded C++** | Interrupts, timing without `delay()`, button debouncing, status lights | [`CropClapUno.ino`](firmware/CropClapUno/CropClapUno.ino) |
| **Electronics** | Sensor, LEDs with resistors, pull-up input, breadboard wiring | [The circuit](#the-circuit) |
| **Communication** | Own serial protocol with handshake, heartbeat and automatic reconnect | [`arduino.py`](cropclap/arduino.py) |
| **Desktop software** | Qt interface, drawing tools, undo history, global shortcuts, several monitors | [`overlay.py`](cropclap/overlay.py), [`marks.py`](cropclap/marks.py) |
| **Software design** | Camera and Arduino on their own threads, one state machine that decides what may happen | [`states.py`](cropclap/states.py), [`app.py`](cropclap/app.py) |
| **Testing** | 155 automated tests with simulated hands and a simulated Arduino | [`tests/`](tests) |

## Built with

Python, [OpenCV](https://opencv.org), [MediaPipe](https://ai.google.dev/edge/mediapipe), Qt (PySide6), pyserial, Arduino C++,
pytest, and Claude as AI assistant.

## Try it

You need Windows, 64-bit Python 3.12 and a webcam. The Arduino is only needed for the clap.

1. Download the project: **Code > Download ZIP**, then unpack it.
2. Double-click `CropClap.cmd`. The first start installs what it needs.
3. Connect the Uno and click **Set up Arduino** in the app, or upload `CropClapUno.ino` with the Arduino IDE.
4. Give a thumbs up.

<details>
<summary><b>Set the clap sensor</b></summary>

Open **Calibration** in the app. Turn the small blue screw on the sensor until its second light is just off when the room is
quiet. Then clap: one tall bar per clap is right. In a noisy room, switch to two claps in the settings.

</details>

<details>
<summary><b>Serial protocol</b></summary>

115200 baud, one letter or one short line at a time.

| PC to Uno | Meaning | Uno to PC | Meaning |
|---|---|---|---|
| `?` | Hello and heartbeat | `SOUND` | A sound started |
| `I` | Ready, red | `BURST 14 38` | It ended: 14 edges in 38 ms |
| `A` | Selecting, yellow blinks | `BUTTON` | Button pressed |
| `L` | Area locked, yellow | `D 1` | Live sensor level, for calibration |
| `S` | Saved, green | `CROPCLAP 1` | Firmware version |

If the PC is silent for five seconds, the Uno goes back to red by itself.

</details>

<details>
<summary><b>Project structure</b></summary>

```
main.py            starts the app
cropclap/          the app: camera, gestures, clap, editor, windows
firmware/          Arduino sketch and compiled version
tests/             automated tests
scripts/           run the tests, build an .exe
models/            hand model by Google
```

Run the tests with `scripts\run_tests.cmd`.

</details>

<details>
<summary><b>If something does not work</b></summary>

| Problem | Try |
|---|---|
| Arduino not found | Another USB cable. Some cables only charge |
| Port is busy | Close the Serial Monitor of the Arduino IDE |
| Camera does not open | Close Teams or Zoom, and check the camera permission in Windows |
| Hands are not seen well | More light from the front |
| A clap does nothing | Turn the blue screw on the sensor a little |

</details>

## Privacy

Everything runs on your own computer. Camera pictures and screenshots are never uploaded.

## License

[MIT](LICENSE). The hand model in `models/` is by Google, under Apache 2.0.

---

<sub>Made by [Talal Al Meshal](https://talalalmeshal.com). Also by me: [SkyStacker](https://github.com/calisthenictam/skystacker), a tower game played with your bare hand.</sub>
