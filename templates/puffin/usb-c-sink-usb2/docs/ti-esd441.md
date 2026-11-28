# TI ESD441 datasheet: points used

Source: "ESD441 1-Channel ±30kV Unidirectional ESD Diode in an 0201 and 0402 Package",
SLVSH26C, April 2023, revised August 2026 (Rev. C), 22 pages, supplied by Eli as `esd441.pdf` in
this folder. Paraphrased. The template uses the DPY package (DFN1006, 1.0 mm × 0.6 mm), orderable
as ESD441DPYR.

- **Section 4, Table 4-1 Pin Functions, p. 3** (Figure 4-2, DPY package top view): pin 1 IO, the
  protected channel; pin 2 GND, connect to ground. The device is unidirectional (title and
  Section 3).
- **Section 5.1 Absolute Maximum Ratings, p. 4:** peak pulse per IEC 61000-4-5 (8/20 µs):
  45 W power, 6 A current, measured at 25 °C, voltages relative to GND.
- **Section 5.3 ESD Ratings, IEC, p. 4:** IEC 61000-4-2 ±30 kV contact and ±30 kV air gap.
- **Section 5.4 Recommended Operating Conditions, p. 4:** IO-to-GND input voltage 0 V to 5.5 V.
- **Section 5.6 Electrical Characteristics (TA = 25 °C), p. 6:**
  - VRWM, reverse stand-off: 5.5 V, listed in the MAX column (IIO < 100 nA across temperature).
    Rev. C's revision history (p. 11) says the 5.5 V VRWM *minimum* limit was removed, so 5.5 V
    is now the stated maximum working voltage.
  - ILEAK: 1 nA typical, 50 nA maximum, at VIO = 5.5 V (DPL and DPY).
  - VBR, breakdown at IIO = 1 mA, IO to GND: 6 V min, 7 V typ, 8 V max.
  - VCLAMP, DPY package, surge IPP = 6 A, 8/20 µs, IO to GND: 8.6 V typical. (TLP figures for
    DPY: 7.1 V at 1 A, 7.3 V at 5 A, 8.2 V at 16 A. The DPL package is lower: 7.6 V at 6 A.)
  - CL, line capacitance: 1 pF typical (VIO = 0 V, 1 MHz).
- **Section 6.1 Application Information, p. 10:** connect in parallel with the downstream
  circuit being protected; for layout, TI points to its ESD Packaging and Layout Guide.
- **Section 9, DPY0002A package outline and Example Board Layout, pp. 17-18:** land pattern two
  pads 0.3 mm × 0.5 mm, centres 0.7 mm apart, corner radius 0.05 mm typical; solder-mask defined
  is preferred.

## Footprint check

KiCad 9.0.0 has `Package_SON:Texas_DPY0002A_0.6x1mm_P0.65mm` (TI's DPY0002A by name). Checked by
reading the `.kicad_mod` on 2026-11-27: pad 1 at x = −0.35 mm and pad 2 at x = +0.35 mm, each
0.3 mm × 0.5 mm. That matches TI's land pattern (0.7 mm centres, 0.3 × 0.5 mm pads). One
difference: the corners are roundrect ratio 0.25, which is a 0.075 mm radius, against TI's
0.05 mm; Eli accepted that difference (docs/REVIEW.md item 5, 2026-11-27). Pad 1 is IO, as in
Table 4-1.

The Nexperia-style `Diode_SMD:D_SOD-882` (also DFN1006-2) does not match: its pads are
0.4 mm × 0.7 mm.
