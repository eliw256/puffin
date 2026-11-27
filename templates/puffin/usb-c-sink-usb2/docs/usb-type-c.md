# USB Type-C Cable and Connector Specification Release 2.5 (March 2026): points used

Source: usb.org document library, archive "USB Type-C 2.5 Release 202603.zip" (29,756,254
bytes), file "USB Type-C Spec R2.5 - March 2026.pdf" (442 pages), downloaded and read on
2026-11-26. Paraphrased; page numbers are the printed page numbers.

- **Table 4-28 Sink CC Termination (Rd) Requirements, p. 245.** A sink's Rd is a 5.1 kOhm resistor
  to GND, either +/-20% (cannot detect the source's power capability) or +/-10% (can). A voltage
  clamp (1.1 V nominal) is the third option. The resistance is the total equivalent resistance
  into the CC pin, internal resistances included (note 2).
- **Section 4.5.2.2.3.1 Unattached.SNK State Requirements, p. 180.** Both CC1 and CC2 are
  terminated to ground through Rd, independently.
- **Table 3-5 USB Type-C Receptacle Interface Pin Assignments for USB 2.0-only Support, p. 77.**
  - Pins: A1/A12/B1/B12 GND; A4/A9/B4/B9 VBUS; A5 CC1, B5 CC2; A6 Dp1, A7 Dn1, B6 Dp2, B7 Dn2;
    A8 SBU1, B8 SBU2.
  - Note 2: Dp1 and Dp2 may be shorted on the device as close to the receptacle as possible, as
    may Dn1 and Dn2; the shorting trace should not exceed 3.5 mm.
  - Note 3: SBU1 and SBU2 are not connected unless required for a specified purpose.
  - Notes 4 and 5: all VBUS pins are bussed together on the PCB, and all GND pins are bussed
    together.
- **Section 3.2.1 Interface Definition, note 11 to Figure 3-1, p. 47.** The receptacle shell is
  connected to the PCB ground plane.
- **VBUS range.** The Terms (p. 35) define vSafe5V by reference to the USB PD specification, which
  has not been read. Section 4.8.1.2 (p. 233) gives 4.75 V to 5.5 V at no load, but only for
  USB-based chargers with a captive cable.
