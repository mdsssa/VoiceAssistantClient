/*
 * Kera 16x16 display firmware: USB serial -> WS2812B panel.
 *
 * Protocol (from display/serial_link.py):
 *   A5 5A | type 0x01 | length (2 bytes, little endian) | 768 RGB bytes | crc8(payload)
 *
 * The frame is row-major, WIDTH x HEIGHT, RGB888. All panel settings live in the
 * config block below; every value can also be overridden from platformio.ini
 * with -DNAME=value, so the source does not have to be edited per panel.
 *
 * Power the panel from a separate 5 V supply; USB only powers the ESP32 and
 * carries data. Do not power 256 LEDs from a USB port.
 */

#include <Arduino.h>
#include <FastLED.h>

// --- panel config (override with -D... build flags if needed) --------------

#ifndef LED_PIN
#define LED_PIN 16
#endif

#ifndef WIDTH
#define WIDTH 16
#endif

#ifndef HEIGHT
#define HEIGHT 16
#endif

#ifndef NUM_LEDS
#define NUM_LEDS (WIDTH * HEIGHT)
#endif

// One global cap for the whole panel. 40 is about 16% of full scale: a 16x16
// panel at 255 draws ~15 A, which no USB port and no 2 A supply can deliver.
// Prefixed with PANEL_ because FastLED has a ClearFlags::BRIGHTNESS enum member,
// so a plain -DBRIGHTNESS=... would break the library headers.
#ifndef PANEL_BRIGHTNESS
#define PANEL_BRIGHTNESS 40
#endif

// FastLED scales frames down when the estimated draw exceeds this limit.
#ifndef PANEL_MAX_MA
#define PANEL_MAX_MA 2000
#endif

// 1 for a snake-wired panel, 0 for a panel wired row by row.
#ifndef SERPENTINE
#define SERPENTINE 1
#endif

#ifndef BAUD
#define BAUD 921600
#endif

// ---------------------------------------------------------------------------

static const uint8_t MAGIC0 = 0xA5;
static const uint8_t MAGIC1 = 0x5A;
static const uint8_t FRAME_TYPE = 0x01;
static const uint16_t FRAME_BYTES = WIDTH * HEIGHT * 3;
static const unsigned long LINK_TIMEOUT_MS = 3000;

CRGB leds[NUM_LEDS];
uint8_t payload[FRAME_BYTES];
uint16_t payload_pos = 0;
uint16_t payload_len = 0;
uint8_t expected_crc = 0;
uint8_t rx_state = 0;
unsigned long last_frame_ms = 0;
bool blanked = true;

uint8_t crc8(const uint8_t *data, uint16_t length) {
  uint8_t crc = 0;
  for (uint16_t i = 0; i < length; i++) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; bit++) {
      crc = (crc & 0x80) ? ((crc << 1) ^ 0x07) : (crc << 1);
    }
  }
  return crc;
}

uint16_t xy(uint8_t x, uint8_t y) {
#if SERPENTINE
  if (y & 1) {
    return y * WIDTH + (WIDTH - 1 - x);
  }
#endif
  return y * WIDTH + x;
}

void show_frame() {
  for (uint8_t y = 0; y < HEIGHT; y++) {
    for (uint8_t x = 0; x < WIDTH; x++) {
      uint16_t src = (y * WIDTH + x) * 3;
      leds[xy(x, y)] = CRGB(payload[src], payload[src + 1], payload[src + 2]);
    }
  }
  FastLED.show();
  last_frame_ms = millis();
  blanked = false;
}

void handle_byte(uint8_t b) {
  switch (rx_state) {
    case 0:
      if (b == MAGIC0) rx_state = 1;
      break;
    case 1:
      rx_state = (b == MAGIC1) ? 2 : (b == MAGIC0 ? 1 : 0);
      break;
    case 2:
      rx_state = (b == FRAME_TYPE) ? 3 : 0;
      break;
    case 3:
      payload_len = b;
      rx_state = 4;
      break;
    case 4:
      payload_len |= (uint16_t)b << 8;
      if (payload_len != FRAME_BYTES) {
        rx_state = 0;
      } else {
        payload_pos = 0;
        rx_state = 5;
      }
      break;
    case 5:
      payload[payload_pos++] = b;
      if (payload_pos >= payload_len) rx_state = 6;
      break;
    case 6:
      expected_crc = b;
      rx_state = 0;
      if (crc8(payload, payload_len) == expected_crc) {
        show_frame();
      }
      break;
    default:
      rx_state = 0;
      break;
  }
}

void setup() {
  Serial.setRxBufferSize(4096);
  Serial.begin(BAUD);

  FastLED.addLeds<WS2812B, LED_PIN, GRB>(leds, NUM_LEDS);
  FastLED.setMaxPowerInVoltsAndMilliamps(5, PANEL_MAX_MA);
  FastLED.setBrightness(PANEL_BRIGHTNESS);
  FastLED.clear(true);

  // Short power/wiring check: red, green, blue. If red looks green, change the
  // color order in addLeds() from GRB to RGB.
  fill_solid(leds, NUM_LEDS, CRGB::Red);
  FastLED.show();
  delay(300);
  fill_solid(leds, NUM_LEDS, CRGB::Green);
  FastLED.show();
  delay(300);
  fill_solid(leds, NUM_LEDS, CRGB::Blue);
  FastLED.show();
  delay(300);
  FastLED.clear(true);

  last_frame_ms = millis();
  blanked = true;
}

void loop() {
  while (Serial.available() > 0) {
    handle_byte(static_cast<uint8_t>(Serial.read()));
  }

  if (!blanked && millis() - last_frame_ms > LINK_TIMEOUT_MS) {
    FastLED.clear(true);
    blanked = true;
  }
}
