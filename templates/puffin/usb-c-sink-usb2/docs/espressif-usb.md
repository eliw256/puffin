# Espressif ESP32-S3 Hardware Design Guidelines: USB-related points

Sources: docs.espressif.com, "latest" HTML build (source commit 192b0a3), read on 2026-11-26;
and the PDF of the same guidelines, "Release master", built Nov 27, 2026 (42 pages, revision
history up to v1.9), downloaded on 2026-11-27. The PDF's page numbers: section 1.3.2 Power Supply
p. 5, section 1.3.13 USB pp. 18-19 (Fig. 10 on p. 19). Paraphrased.

## Schematic Checklist, USB
https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html#usb

- GPIO19 and GPIO20 can be used as USB D- and D+ respectively.
- Reserve series resistors on the USB traces, initial value 22 or 33 ohm, close to the chip.
- Reserve capacitors to ground on the USB traces, close to the chip; they may initially be left
  unpopulated.
- The figure "ESP32-S3 USB RC Schematic" (Fig. 10, p. 19 of the PDF below) shows series
  resistors R13/R14 marked 22/33 on USB_DP/USB_DM at the chip side, and capacitors C32/C33 to GND
  marked NC, with no value.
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
