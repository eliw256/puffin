# ST USBLC6-2 datasheet: points used

Source: "Datasheet - USBLC6-2 - Very low capacitance ESD protection", DS4260 Rev 7, 24-Dec-2021,
20 pages: the current st.com revision, supplied by Eli as DS_usblc6-2.pdf in this folder.
Doc ID 11265 Rev 5 (24-Oct-2011, 14 pages, read earlier from JLCPCB's copy for part C7519) has
the same pinout, application circuit and Table 2 values. Rev 7 changed Section 1 Characteristics:
the junction temperature range is -40 to +150 C (Rev 5: -40 to +125 C). Paraphrased.

- **Functional diagram (top view), p. 1.** SOT23-6L (USBLC6-2SC6): pin 1 I/O1, 2 GND, 3 I/O2,
  4 I/O2, 5 VBUS, 6 I/O1.
- **Table 2 Electrical characteristics (Tamb = 25 C), p. 2.**
  - IRM, leakage: 10 nA typical, 150 nA maximum, at VRM = 5.25 V.
  - VBR, breakdown between VBUS and GND: 6 V minimum at IR = 1 mA.
  - VCL, clamping on any I/O pin to GND: 12 V max at IPP = 1 A, 17 V max at IPP = 5 A (8/20 us).
  - No separate stand-off or breakdown figure is given for the I/O pins.
- **Versus vSafe5V (USB PD R3.3 Table 4.9: 4.75 to 5.5 V).** The datasheet specifies the device at
  5.25 V (the USB 2.0 VBUS maximum, per the Rev 4 note in the revision history), not at 5.5 V.
  The 6 V minimum breakdown is above 5.5 V, so the device does not conduct at vSafe5V max, but
  its leakage between 5.25 V and 5.5 V is not specified. Puffin reports this as rating-margin.
- **Section 2.3 How to ensure good ESD protection, p. 6.** Keep the tracks from the data lines to
  the I/O pins, from VCC to the VBUS pin, and from the GND plane to the GND pin as short as
  possible (rail-to-rail topology).
- **Section 2.5 Figure 13 USB 2.0 port application diagram, p. 9.** The upstream device side
  shows the USBLC6-2SC6 on D+ and D-, its VBUS connection on the bus VBUS line, GND to ground, and
  a capacitor from VBUS to GND with no value.
