// CropClap firmware for Arduino Uno R3 (ATmega328P), 115200 baud.
// HW-484 DO -> D2, optional button D3 -> GND, LEDs: red D8, yellow D9, green D10.
//
// The computer sends single letters (the first line is the same as in the older ClapCrop sketch):
//   ?  hello / heartbeat     I  standby (red)   A  cropping (yellow blinks)
//   L  locked (yellow)       S  saved (green)
// and short commands that end with a newline:
//   v      version           m0/m1  live sensor report off/on
//   p0..2  edge that counts: any, rising, falling
//   q<ms>  silence needed before a new sound counts
//   t0..3  LED test: off (back to normal), red, yellow, green
// The board answers with lines: CLAPCROP1, CROPCLAP 1, SOUND, BURST <edges> <ms>, D <level>, BUTTON.
#include <Arduino.h>

const byte MIC = 2, BUTTON = 3, RED = 8, YELLOW = 9, GREEN = 10;
const unsigned long HOST_TIMEOUT = 5000, BLINK_MS = 450, BURST_END = 60, REPORT_MS = 50;

volatile unsigned int edges = 0;
volatile unsigned long lastEdge = 0;
void onEdge() { edges++; lastEdge = millis(); }

char mode = 'I';
byte test = 0;
unsigned long lastHost = 0, quietMs = 350;
bool burst = false;
unsigned long burstStart = 0, burstLast = 0, previousEnd = 0;
unsigned int burstEdges = 0;
bool monitor = false;
int lastLevel = -1;
unsigned long lastReport = 0;
bool raw = HIGH, stable = HIGH;
unsigned long buttonChange = 0;
char command[8];
byte length = 0;

void leds(bool r, bool y, bool g) {
  digitalWrite(RED, r); digitalWrite(YELLOW, y); digitalWrite(GREEN, g);
}

void showLeds(unsigned long now) {
  if (now < 660) { leds(now < 220, now >= 220 && now < 440, now >= 440); return; }  // start-up test
  if (test) { leds(test == 1, test == 2, test == 3); return; }
  leds(mode == 'I', mode == 'L' || (mode == 'A' && (now / BLINK_MS) % 2 == 0), mode == 'S');
}

void listenTo(byte edge) {
  detachInterrupt(digitalPinToInterrupt(MIC));
  attachInterrupt(digitalPinToInterrupt(MIC), onEdge, edge == 1 ? RISING : edge == 2 ? FALLING : CHANGE);
}

void runCommand() {
  command[length] = 0;
  length = 0;
  long n = atol(command + 1);
  switch (command[0]) {
    case 'v': Serial.println(F("CROPCLAP 1")); break;
    case 'm': monitor = n == 1; lastLevel = -1; break;
    case 'p': listenTo((byte)n); break;
    case 'q': quietMs = constrain(n, 60, 3000); break;
    case 't': test = constrain(n, 0, 3); break;
  }
}

void readHost(unsigned long now) {
  while (Serial.available()) {
    char c = Serial.read();
    if (length) {                                   // in the middle of a command
      if (c == '\n') runCommand();
      else if (c != '\r' && length < sizeof(command) - 1) command[length++] = c;
    } else if (c == '?') {
      lastHost = now;
      Serial.println(F("CLAPCROP1"));
    } else if (c == 'I' || c == 'A' || c == 'L' || c == 'S') {
      mode = c;
    } else if (c >= 'a' && c <= 'z') {
      command[length++] = c;
    }
  }
  if (now - lastHost > HOST_TIMEOUT) { mode = 'I'; test = 0; monitor = false; }   // the app is gone
}

void listenForSound(unsigned long now) {
  noInterrupts();
  unsigned int n = edges;
  unsigned long when = lastEdge;
  edges = 0;
  interrupts();
  if (n) {
    if (!burst) {
      burst = true; burstStart = when; burstEdges = 0;
      // Only a sound after silence counts, so music or an echo does not trigger again and again.
      if (now > 700 && when - previousEnd >= quietMs) Serial.println(F("SOUND"));
    }
    burstEdges += n;
    burstLast = when;
  } else if (burst && now - burstLast > BURST_END) {
    burst = false;
    previousEnd = burstLast;
    Serial.print(F("BURST ")); Serial.print(burstEdges);
    Serial.print(' '); Serial.println(burstLast - burstStart);
  }
}

void reportLevel(unsigned long now) {
  if (!monitor || now - lastReport < REPORT_MS) return;
  int level = digitalRead(MIC);
  if (level == lastLevel) return;
  lastLevel = level; lastReport = now;
  Serial.print(F("D ")); Serial.println(level);
}

void readButton(unsigned long now) {
  bool b = digitalRead(BUTTON);
  if (b != raw) { raw = b; buttonChange = now; }
  if (now - buttonChange >= 35 && stable != raw) {
    stable = raw;
    if (!stable) Serial.println(F("BUTTON"));
  }
}

void setup() {
  pinMode(MIC, INPUT);
  pinMode(BUTTON, INPUT_PULLUP);
  for (byte p = RED; p <= GREEN; p++) pinMode(p, OUTPUT);
  Serial.begin(115200);
  listenTo(0);
  Serial.println(F("CLAPCROP1"));
}

void loop() {
  unsigned long now = millis();
  readHost(now);
  listenForSound(now);
  reportLevel(now);
  readButton(now);
  showLeds(now);
}
