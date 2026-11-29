# GCT USB4105 drawing: points used

Source: GCT (Global Connector Technology) drawing "USB4105", USB Type C Receptacle for USB 2.0,
SMT, PCB top mount. Revision B (PCN B4, dated 18/12/23), drawing date 4 October 2019, 2 sheets
(164,547 bytes), from https://gct.co/files/drawings/usb4105.pdf, downloaded on 2026-11-26. The
drawing is marked confidential and copyright of GCT, so only these facts are recorded here.

- **Ordering grid:** USB4105-GF-A is gold-flash contact plating (GF), blank shell stake length
  (0.95 mm) and tape and reel (A).
- **Mating pin/signal table (sheet 1):** A1 and A12 GND, A4 and A9 VBUS, A5 CC1, A6 Dp1, A7 Dn1,
  A8 SBU1; B1 and B12 GND, B4 and B9 VBUS, B5 CC2, B6 Dp2, B7 Dn2, B8 SBU2; SHELL GND. This is
  the same assignment as Type-C Table 3-5.
- **Recommended PCB layout (as viewed from the component side):** the pads from left to right are
  A1/B12, A4/B9, B8, A5, B7, A6, A7, B6, A8, B5, B4/A9, B1/A12. The outer pairs share a pad and
  are on the same net. There are two locating holes and four shell tabs. KiCad 9.0.0's
  USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal footprint has the same order and
  pitch, with the shared pads as coincident pads.
- **Electrical:** 5.00 A collectively for the VBUS pins, 6.25 A for GND, 1.25 A for A5/B5,
  0.25 A per pin otherwise; 48 V DC voltage rating.
