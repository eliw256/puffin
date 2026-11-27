# Espressif ESP32-S3 Hardware Design Guidelines: USB-related points

Source: docs.espressif.com, "latest" build (page footer "Copyright 2023 - 2026", source commit
192b0a3), read via web fetch on 2026-11-26. Paraphrased; see the URLs for the exact text.

## Schematic Checklist, USB
https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html#usb

- GPIO19 and GPIO20 can be used as USB D- and D+ respectively.
- Reserve series resistors on the USB traces, initial value 22 or 33 ohm, close to the chip.
- Reserve capacitors to ground on the USB traces, close to the chip; they may initially be left
  unpopulated.
- The figure "ESP32-S3 USB RC Schematic" shows the RC network. It is an image; its component
  values were not read (TODO(verify)).
- USB_D+ toggles at power-up; add an external pull-up if a stable initial level is needed (no
  value given).
- The USB section gives no ESD/TVS or VBUS recommendation.

## Schematic Checklist, Power Supply
https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html#power-supply

- At the main power entrance: an ESD protection diode and at least 10 uF of capacitance.

## PCB Layout Design, USB
https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/pcb-layout-design.html#usb

- Reserve space for the resistors and capacitors on the USB traces, close to the chip.
- Route D+/D- as a differential pair, parallel and equal length, 90 ohm +/-10% differential
  impedance; minimize vias, with ground return vias at transitions; continuous ground reference
  beneath; surround with ground copper.
