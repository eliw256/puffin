# ST USBLC6-2 datasheet: points used

Source: "Very low capacitance ESD protection", USBLC6-2, Doc ID 11265 Rev 5, 24-Oct-2011,
14 pages (224,255 bytes). Downloaded on 2026-11-26 from the datasheet link on JLCPCB's page for
part C7519, because st.com refused automated downloads. st.com publishes a newer revision; check
these points against it. Paraphrased.

- **Figure 1 Functional diagram (top view), p. 1.** SOT23-6L (USBLC6-2SC6): pin 1 I/O1, 2 GND,
  3 I/O2, 4 I/O2, 5 VBUS, 6 I/O1. Features include ESD protection of VBUS and two data lines.
- **Section 2.3 How to ensure good ESD protection, p. 5.** Keep the tracks from the data lines to
  the I/O pins, from VCC to the VBUS pin, and from the GND plane to the GND pin as short as
  possible.
- **Section 2.5 Figure 14 USB 2.0 port application diagram, p. 8.** Upstream device side: the
  USBLC6-2SC6 sits on D+ and D- between the connector and the transceiver. Its VBUS connection goes
  to the bus VBUS line and its GND to ground. A capacitor from VBUS to GND is drawn at the device,
  with no value.
