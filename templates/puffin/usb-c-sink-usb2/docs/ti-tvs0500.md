# TI TVS0500 datasheet: points used

Source: "TVS0500 5-V Flat-Clamp Surge Protection Device", SLVSED2C, December 2017, revised
November 2019 (Rev. C), 22 pages. Downloaded with Eli's approval on 2026-11-27 from
https://www.ti.com/lit/ds/symlink/tvs0500.pdf (1,352,964 bytes) as `tvs0500.pdf` in this folder
(gitignored). Paraphrased.

- **Section 5 Device Comparison Table, p. 3:** VRWM 5 V, clamping 9.2 V at IPP 43 A (8/20 µs),
  unidirectional, SON package.
- **Section 6 Pin Configuration and Functions, p. 4** (DRV package, 6-pin SON, top view): IN on
  pins 4, 5 and 6 (the ESD- and surge-protected channel); GND on pins 1, 2, 3 and the exposed
  thermal pad.
- **Section 7.1 Absolute Maximum Ratings, p. 5 (TA = 27 °C):** IEC 61000-4-5 (8/20 µs) 43 A and
  400 W; IEC 61643-321 (10/1000 µs) 20 A and 180 W; DC breakdown current 50 mA.
- **Section 7.3 ESD Ratings, IEC, p. 5:** IEC 61000-4-2 ±24 kV contact, ±30 kV air gap.
- **Section 7.4 Recommended Operating Conditions, p. 5:** VRWM, reverse stand-off, 5 V (NOM
  column).
- **Section 7.6 Electrical Characteristics, p. 6:**
  - ILEAK at VIN = VRWM: 0.07 nA typ, 5.5 nA max at 27 °C (220 nA max at 85 °C, 755 nA at 105 °C).
  - VBR at 1 mA, IO to GND: 7.5 V min, 7.9 V typ, 8.4 V max.
  - VCLAMP, 43 A 8/20 µs, IO to GND, VIN = 0 V before the surge, 27 °C: 9.2 V typ, 9.5 V max.
    (24 A: 8.6 V typ, 8.8 V max.)
  - CIN at VIN = 5 V, 1 MHz: 155 pF typ.
  - Maximum slew rate, 0 to VRWM rising edge, at 1 mA peak: 2.5 V/µs at 27 °C, 0.7 V/µs at 105 °C.
- **Section 8.5.3 Transient Performance, p. 10:** keep the input slew rate below 2.5 V/µs at room
  temperature (0.7 V/µs at 125 °C). Faster edges make the device clamp and draw current for a few
  microseconds, slowing the rise. That does no harm, but regular fast swings can overheat it.
- **Section 10 Power Supply Recommendations, p. 12:** do not violate the recommended input range,
  0 V to 5 V.
- **Section 11.1 Layout Guidelines, p. 13:** place close to the connector; keep unprotected
  traces away from the protected trace between the TVS and the connector; route protected traces
  straight with rounded corners.
- **DRV0006A Example Board Layout, p. 20:** signal pads 0.45 mm × 0.3 mm, 0.65 mm pitch, pad
  centres 1.95 mm apart across the package; exposed pad 1.0 mm × 1.6 mm (pad 7), optional
  0.2 mm vias 1.1 mm apart; corner radius 0.05 mm; non-solder-mask defined preferred.

## Against this template's VBUS

- **Stand-off:** 5 V, below vSafe5V max (5.5 V, USB PD R3.3 Table 4.9). Breakdown is 7.5 V
  minimum, so the rating rule reports `rating-margin`, not an error. Section 10 is stronger
  than a margin, though: TI recommends keeping the input within 0 to 5 V.
- **Slew rate:** a VBUS hot-plug edge can rise faster than 2.5 V/µs. If it does, the device
  clamps briefly at each plug-in (Section 8.5.3).

## Footprint check

KiCad 9.0.0 has no `Texas_DRV0006A` footprint. The nearest, `Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm`
(read 2026-11-27), has the same 1.0 × 1.6 mm exposed pad and 0.65 mm pitch, but its signal pads
are 0.375 × 0.4 mm at x = ±0.8875 mm, against TI's 0.45 × 0.3 mm at ±0.975 mm. Not a match, so
the part carries no footprint.
