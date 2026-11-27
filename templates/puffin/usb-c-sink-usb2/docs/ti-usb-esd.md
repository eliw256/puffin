# TI app note "ESD and Surge Protection for USB Interfaces": points used

Source: SLVAF82B, August 2022, revised January 2024 (Rev. B), 18 pages plus notice, supplied by
Eli as `slvaf82b.pdf` in this folder. Paraphrased.

- **Section 7.2 ESD Protection Requirements, p. 14** (USB Type-C):
  - D+ and D-: stand-off at least the operating voltage (typically 3.3 V), capacitance under
    4 pF for 480 Mbps, clamping below the downstream part's absolute maximum.
  - CC: the CC pins can reach 5 V, so the diode's stand-off (VRWM) should be at least 5 V.
  - VBUS: the operating voltage is 5 V; an ESD diode with a working voltage of at least 5 V is
    recommended.
  - IEC 61000-4-2: at least 8 kV contact and 15 kV air gap recommended.
- **Table 7-1 USB Type-C Device Recommendations, p. 14:** ESD441, VRWM 5.5 V, 30/30 kV,
  1 pF, 1 channel, listed for CC and VBUS. (The table gives only the DFN0603 package; the DPY
  package was added to the ESD441 datasheet later, in its Rev. B, December 2025.)
- **Section 7.3 System Level Designs, Figure 7-2, p. 15:** single-channel diodes on each line
  between the connector and the controller, placed as close to the connector as design rules
  allow; ESD441 shown on the CC pins and VBUS.
- **Section 8 USB Power Delivery (USB-PD) Surge Protection, Section 8.2 VBUS Protection and
  Table 8-1 USB-PD VBUS Surge Protection Recommendations, p. 16:** for surge (for example
  inductive ringing on plug or unplug under load), use a TVS whose clamping keeps the system below
  its maximum. For a 5 V USB-PD level the table lists TVS0500, 9 V surge clamping, DRV package
  (2 mm × 2 mm). The table sits in the USB-PD section; it is not part of the Type-C ESD
  recommendations in Section 7.
